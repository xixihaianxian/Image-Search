from PIL import Image
from crud import inquiry
from pathlib import Path
from heapq import nlargest
from schema import retrieve as retrieve_schema
from urllib.parse import quote
from typing import List,Optional,Tuple,Dict
from loguru import logger
from fastapi import UploadFile,File,status,HTTPException
from starlette.concurrency import run_in_threadpool
from model import retrieve as retrieve_model
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import SQLAlchemyError
import os
from uuid import uuid4
from utils import vgg16_feature_extraction,data_collection,openclip_feature_extraction
from torch.utils import data
import torch
from torch.nn import functional as F
import numpy as np
import faiss

async def fetch_image_from_folder(folder:str,config_path:Optional[str])->List[retrieve_schema.ImageInfo]:
    """
    Args:
        folder: 目录地址
        config_path: 配置文件路径
    Returns:
        ImageInfo列表
    """
    config=inquiry.load_config(config_file=config_path)
    image_extensions=config.get("image_extensions")
    folder=Path(folder)
    # 判断目录是否存在
    if not folder.exists():
        logger.error(f"{folder} does not exist!")
        raise FileExistsError(f"{folder} does not exist!") from None
    images=list()
    # 递归的获取目录中的所有文件子目录中的所有文件
    for file in folder.rglob(pattern="*"):
        if file.is_file() and file.suffix.lower() in image_extensions:
            name=file.name
            image_url=f"/retrieve/get/localImage?image={quote(str(file))}"
            image_info=retrieve_schema.ImageInfo(name=name,image_url=image_url)
            images.append(image_info)
    return images

async def loading_image(config_path:str,folder:str,images:List[UploadFile]=File(...))->List[retrieve_schema.ImageInfo]:
    """
    Args:
        config_path: 配置文件路径
        folder: 选择的文件路径
        images: 从前端获取的文件信息
    Returns:
        处理之后的图片信息
    """
    config = inquiry.load_config(config_file=config_path)
    gallery_dir=config.get("gallery_dir")
    image_extensions = config.get("image_extensions")
    thumbnail_height=config["thumbnail"]["size"]["height"]
    thumbnail_width=config["thumbnail"]["size"]["width"]
    # 图片保存在gallery_dir目录的子目录里面，子目录名由选择的目录名决定
    gallery_dir_path=Path(__file__).parent.parent.joinpath(gallery_dir,folder)
    upload_images=list()
    # 如果目录不存在，创建
    if not gallery_dir_path.exists():
        logger.warning(f"{str(gallery_dir_path)} does not exist!")
        gallery_dir_path.mkdir(parents=True,exist_ok=True)
    # 遍历所有的文件数据
    for index,image in enumerate(images):
        image_path=Path(image.filename)
        ext=image_path.suffix.lower()
        if ext not in image_extensions:
            continue
        try:
            dest=gallery_dir_path.joinpath(f"{index:0>4}_{image_path.name}")
            # 将图片流式保存在后端，避免大文件占用内存
            with open(dest,"wb") as file:
                chunk=await image.read(size=1024*1024)
                while chunk:
                    file.write(chunk)
                    chunk=await image.read(size=1024*1024)
            # 从已落盘的文件生成缩略图（上传流已读到 EOF，不能再读）
            with Image.open(dest) as pil_img:
                max_size = (thumbnail_width, thumbnail_height)
                # Image.LANCZOS 是高质量的插值算法，用于缩小图片时保留更多细节
                pil_img.thumbnail(size=max_size, resample=Image.LANCZOS)
                # 缩略图的路径
                thumbnail_path=gallery_dir_path.joinpath(f"{index:0>4}_thumbnail_{image_path.name}")
                # 保存缩略图
                pil_img.save(thumbnail_path)
            upload_images.append(
                retrieve_schema.ImageInfo(
                    name=image.filename,
                    image_url=f"/{gallery_dir}/{folder}/{dest.name}",
                    thumbnail=f"/{gallery_dir}/{folder}/{thumbnail_path.name}",
                )
            )
        except Exception as error:
            # 单张图片处理失败不影响整批上传
            logger.error(f"Failed to load image {image.filename}: {error}")
    return upload_images

# 更新folders表
async def add_folder_data(folder:str,db:AsyncSession)->str:
    """
    Args:
        folder: 前端需要登录的目录
        db: 数据库对象
    Returns:
        缩略图存放目录
    """
    stmt=select(
        retrieve_model.Folders.indicate
    ).where(
        retrieve_model.Folders.folder_path == folder
    )
    result= await db.execute(stmt)
    indicate=result.scalar_one_or_none()
    if not indicate:
        # 随机唯一indicate
        indicate=uuid4().hex
        folder_data=retrieve_model.Folders(
            folder_path=folder,
            name=os.path.basename(folder),
            indicate=indicate,
        )
        db.add(folder_data)
        try:
            await db.commit()
            logger.info(f"Successfully added folder {folder}")
        except SQLAlchemyError:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,detail=f"Failed to log in to {folder}")
    return indicate

def _generate_thumbnail_image_sync(file_path: str,thumbnail_path: str,thumbnail_config: Dict)->str:
    """PIL 解码/缩放/保存是 CPU 密集的同步操作
    Args:
        file_path: 原始图片路径
        thumbnail_path: 缩略图路径
        thumbnail_config: 缩略图配置
    Returns:
        str: 最终生成的缩略图路径
    """
    height = thumbnail_config["size"]["height"]
    width = thumbnail_config["size"]["width"]
    with Image.open(file_path) as pil_img:
        max_size = (width, height)
        pil_img.thumbnail(
            size=max_size,
            resample=Image.LANCZOS
        )
        try:
            pil_img.save(thumbnail_path)
        except OSError:
            logger.warning(
                f"Failed to save thumbnail {thumbnail_path}, "
                f"image mode is {pil_img.mode}"
            )
            # 改成 PNG
            thumbnail_path = (
                os.path.splitext(thumbnail_path)[0] + ".png"
            )
            # PNG 对 RGBA 等模式支持比较好
            pil_img.save(thumbnail_path)
    return thumbnail_path

async def generate_thumbnail_image(file_path: str,thumbnail_path: str,thumbnail_config: Dict)->str:
    """生成缩略图并保存（在线程池中执行，避免阻塞事件循环）
    Args:
        file_path: 原始图片路径
        thumbnail_path: 缩略图路径
        thumbnail_config: 缩略图配置
    Returns:
        str: 最终生成的缩略图路径
    """
    return await run_in_threadpool(
        _generate_thumbnail_image_sync,
        file_path,
        thumbnail_path,
        thumbnail_config,
    )

# 登录folder中的图片数据
async def loging_folder_images(thumbnail_dir:str,folder:str,config_path:str,db:AsyncSession):
    """
    Args:
        folder: 需要操作的目录
        thumbnail_dir: 缩略图存放目录
        config_path: 配置文件路径
        db: 数据库对象
    """
    # 获取配置
    config=inquiry.load_config(config_file=config_path)
    # 缩略图存放目录
    gallery_dir=config["gallery_dir"]
    upload_dir=Path(__file__).parent.parent.joinpath(gallery_dir).resolve()
    thumbnail_folder_path=upload_dir.joinpath(thumbnail_dir)
    folder_path = Path(folder)
    # 获取对应的folder_id
    stmt=select(
        retrieve_model.Folders.id
    ).where(
        retrieve_model.Folders.indicate == thumbnail_dir,
    )
    result = await db.execute(stmt)
    folder_id=result.scalar()
    # image扩展名配置
    image_extensions=config.get("image_extensions")
    # thumbnail配置
    thumbnail_config=config["thumbnail"]
    # thumbnail dir 不存在，收集folder下的所有图片
    if not thumbnail_folder_path.exists():
        logger.info(f"Upload {folder} images")
        # 创建目录
        thumbnail_folder_path.mkdir(parents=True,exist_ok=True)
        for index,file in enumerate(folder_path.rglob("*")):
            if file.is_file():
                if file.suffix.lower() in image_extensions:
                    thumbnail_path=thumbnail_folder_path.joinpath(f"{index:0>4}_thumbnail_{file.name}")
                    thumbnail_path=await generate_thumbnail_image(file_path=str(file),thumbnail_path=str(thumbnail_path),thumbnail_config=thumbnail_config)
                    image_data=retrieve_model.Images(
                        folder_id=folder_id,
                        path=str(file),
                        name=file.name,
                        extension=file.suffix.lower(),
                        thumbnail_path=f"/upload/{thumbnail_dir}/{Path(thumbnail_path).name}"
                    )
                    db.add(image_data)
                    await db.commit()
    # thumbnail dir 存在，更新thumbnail dir下的数据
    else:
        logger.info(f"Update {folder} images")
        stmt=select(
            retrieve_model.Images.path
        ).where(
            retrieve_model.Images.folder_id==folder_id,
        )
        result = await db.execute(stmt)
        db_paths=result.scalars().all()
        file_paths=[str(path) for path in folder_path.rglob("*") if path.is_file() and path.suffix.lower() in image_extensions]
        set_db_paths=set(db_paths)
        missing_paths=[Path(file_path) for file_path in file_paths if file_path not in set_db_paths]
        for missing_path in missing_paths:
            thumbnail_path=thumbnail_folder_path.joinpath(f"thumbnail_{missing_path.name}")
            await generate_thumbnail_image(file_path=str(missing_path),thumbnail_path=str(thumbnail_path),thumbnail_config=thumbnail_config)
            image_data=retrieve_model.Images(
                folder_id=folder_id,
                path=str(missing_path),
                name=missing_path.name,
                extension=missing_path.suffix.lower(),
                thumbnail_path=f"/upload/{thumbnail_dir}/thumbnail_{missing_path.name}"
            )
            db.add(image_data)
            await db.commit()

async def fetch_images(folder:str,page:int,page_size:int,db:AsyncSession):
    offset=(page-1)*page_size
    stmt = (
        select(retrieve_model.Images)
        .join(
            retrieve_model.Folders,
            retrieve_model.Folders.id == retrieve_model.Images.folder_id
        )
        .where(
            retrieve_model.Folders.folder_path == folder
        )
        .limit(
            limit=page_size
        )
        .offset(
            offset=offset
        )
    )
    result=await db.execute(stmt)
    images=result.scalars().all()
    if len(images)==0:
        logger.warning(f"No more pictures!")
        return None
    return images

# 获取模型
async def fetch_model(db:AsyncSession):
    stmt=select(
        retrieve_model.Models.model
    )
    result=await db.execute(stmt)
    models=result.scalars().all()
    return models

async def image_path_to_folder_id(image_path:str,db:AsyncSession)->int:
    """
    Args:
        image_path: 图片路径
        db: 数据库
    Returns:
        目录id
    """
    stmt = select(retrieve_model.Images.folder_id).where(
        retrieve_model.Images.path == image_path
    )
    result = await db.execute(stmt)
    folder_id=result.scalar_one_or_none()
    if folder_id is None:
        logger.error(f"Image missing {image_path}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,detail=f"Image missing {image_path}")
    return folder_id

# 根据目录id获取目录路径
async def folder_id_to_path(folder_id:int,db:AsyncSession)->str:
    stmt=select(
        retrieve_model.Folders.folder_path
    ).where(
        retrieve_model.Folders.id == folder_id
    )
    result=await db.execute(statement=stmt)
    folder_path=result.scalar_one_or_none()
    if folder_path is None:
        logger.error(f"Folder missing {folder_id}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,detail="Folder missing {folder_id}")
    return folder_path

def _vector_root(config: dict) -> Path:
    return Path(__file__).resolve().parent.parent / config["vector_dir"]


def _feature_key(image_path: str, folder_path: str, method: str, folder_id: int) -> str:
    relative_image_path = os.path.relpath(image_path, folder_path)
    return (Path(method) / str(folder_id) / f"{relative_image_path}.npy").as_posix()


def _save_feature(vector: np.ndarray, image_path: str, feature_key: str,
                  method: str, vector_root: Path) -> dict:
    save_path = vector_root / feature_key
    save_path.parent.mkdir(parents=True, exist_ok=True)
    np.save(save_path, vector)
    return {"model": method, "path": image_path, "feature": feature_key}


async def _save_feature_records(records: List[dict], db: AsyncSession):
    if not records:
        return
    table = retrieve_model.ImageFeatures.__table__
    statement = insert(table)
    statement = statement.on_conflict_do_update(
        index_elements=[table.c.model, table.c.path],
        set_={"feature": statement.excluded.feature},
    )
    try:
        await db.execute(statement, records)
        await db.commit()
    except SQLAlchemyError:
        await db.rollback()
        logger.exception("Failed to save image feature records")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                            detail="Failed to save image feature records") from None


async def _images_needing_features(image_path: str, method: str, vector_root: Path,
                                   db: AsyncSession) -> Dict[str, str]:
    folder_id = await image_path_to_folder_id(image_path=image_path, db=db)
    folder_path = await folder_id_to_path(folder_id=folder_id, db=db)
    images = retrieve_model.Images
    features = retrieve_model.ImageFeatures
    result = await db.execute(
        select(images.path, features.feature)
        .outerjoin(features, (features.path == images.path) & (features.model == method))
        .where(images.folder_id == folder_id)
    )
    pending = {}
    for path, cached_key in result:
        feature_key = _feature_key(path, folder_path, method, folder_id)
        # A file alone is not a valid cache hit: the DB may have been rebuilt.
        if cached_key != feature_key or not (vector_root / feature_key).is_file():
            pending[path] = feature_key
    return pending


async def vgg16_image_feature_vector(image_path: str, config_file: str, db: AsyncSession):
    config = inquiry.load_config(config_file=config_file)
    vector_root = _vector_root(config)
    method = "vgg16"
    pending = await _images_needing_features(image_path, method, vector_root, db)
    if not pending:
        return

    extractor = vgg16_feature_extraction.Vgg16FeatureExtractor(config_path=config_file)
    device = extractor.device
    module = data_collection.FeatureStripping(base_model=extractor.load_vgg16()).to(device)
    module.eval()
    dataset = data_collection.VggDataset(image_collection=list(pending), need_transform=True)
    dataloader = data.DataLoader(dataset=dataset, batch_size=16, num_workers=2)
    for image_paths, images in dataloader:
        with torch.no_grad():
            vectors = module(images.to(device)).cpu().numpy()
        records = [
            _save_feature(vector, path, pending[path], method, vector_root)
            for path, vector in zip(image_paths, vectors)
        ]
        await _save_feature_records(records, db)


async def openclip_image_feature_vector(image_path: str, config_file: str, db: AsyncSession):
    config = inquiry.load_config(config_file=config_file)
    vector_root = _vector_root(config)
    method = "openclip"
    pending = await _images_needing_features(image_path, method, vector_root, db)
    if not pending:
        return

    clip_model = openclip_feature_extraction.ClipModel(config=config)
    device = clip_model.device
    model, preprocess = clip_model.load_clip_model()
    model.eval()
    model = model.to(device)
    dataset = openclip_feature_extraction.ClipDataset(images=list(pending), transform=preprocess)
    dataloader = data.DataLoader(dataset=dataset, batch_size=16, num_workers=2)
    for images, image_paths in dataloader:
        with torch.no_grad(), torch.autocast(device_type=device.type):
            features = F.normalize(model.encode_image(images.to(device)), dim=-1, p=2)
            vectors = features.float().cpu().numpy()
        records = [
            _save_feature(vector, path, pending[path], method, vector_root)
            for path, vector in zip(image_paths, vectors)
        ]
        await _save_feature_records(records, db)


async def feature_by_image_path_form_vgg16(image_path:str,config_file:str)->np.ndarray:
    """
    Args:
        image_path: 图片路径
        config_file: 配置文件
    Returns:
        numpy数组，一维
    """
    feature_extract = vgg16_feature_extraction.Vgg16FeatureExtractor(config_path=config_file)
    device = feature_extract.device
    vgg16=feature_extract.load_vgg16()
    module=data_collection.FeatureStripping(base_model=vgg16)
    module.eval()
    target_image_dateset=data_collection.VggDataset([image_path],need_transform=True)
    _,target_image=target_image_dateset[0]
    target_image=target_image.unsqueeze(0)
    with torch.no_grad():
        module=module.to(device=device)
        target_image=target_image.to(device=device)
        target_feature=module(target_image)
    target_feature=target_feature.squeeze(0).cpu().numpy()
    return target_feature

# 获取特征向量来根据openclip
async def feature_by_image_path_from_openclip(image_path:str,config)->np.ndarray:
    """
    Args:
        image_path: 图片路径
        config: 配置文件
    Returns:
        特征向量，numpy数组形式
    """
    # config=inquiry.load_config(config_file=config_file)
    clip_model=openclip_feature_extraction.ClipModel(config=config)
    # 获取设备
    device=clip_model.device
    model,preprocess=clip_model.load_clip_model()
    model.eval()
    # 将模型移动到设备上
    model=model.to(device=device)
    image=Image.open(image_path).convert("RGB")
    image=preprocess(image).unsqueeze(0)
    # 将数据移动到设备上
    image=image.to(device=device)
    with torch.no_grad(), torch.autocast(device_type=device.type):
        image_feature=model.encode_image(image)
        image_feature=F.normalize(input=image_feature,dim=-1,p=2)
    image_feature=image_feature.squeeze(dim=0).cpu().numpy()
    return image_feature

async def _load_gallery_features(image_path: str, method: str, vector_root: Path, db: AsyncSession):
    folder_id = await image_path_to_folder_id(image_path=image_path, db=db)
    images = retrieve_model.Images
    features = retrieve_model.ImageFeatures
    result = await db.execute(
        select(features.feature, images.path, images.thumbnail_path, images.name, images.extension)
        .join_from(features, images, images.path == features.path)
        .where(features.model == method, images.folder_id == folder_id)
    )
    candidates = []
    for key, path, thumbnail, name, extension in result:
        relative_path = Path(key)
        # Skip legacy absolute paths. Feature generation refreshes those records.
        if relative_path.anchor or ".." in relative_path.parts:
            continue
        feature_file = vector_root / relative_path
        if not feature_file.is_file():
            continue
        candidates.append(({
            "feature": key,
            "thumbnail": thumbnail,
            "image": path,
            "name": name,
            "extension": extension,
        }, np.load(feature_file)))
    return candidates


async def _query_vector(target_image: str, method: str, config_file: str, config: dict) -> np.ndarray:
    if method == "vgg16":
        return await feature_by_image_path_form_vgg16(image_path=target_image, config_file=config_file)
    if method == "openclip":
        return await feature_by_image_path_from_openclip(image_path=target_image, config=config)
    raise ValueError(f"Unsupported method: {method}")


# Full cosine search.
async def slow_search_images(target_image: str, image_path: str, config_file: str,
                             db: AsyncSession, method: str, top: int):
    if top <= 0:
        return []
    config = inquiry.load_config(config_file=config_file)
    candidates = await _load_gallery_features(image_path, method, _vector_root(config), db)
    if not candidates:
        return []
    target = await _query_vector(target_image, method, config_file, config)
    results = (
        {**image, "similarity": vgg16_feature_extraction.array_cosine_similarity(target, vector)}
        for image, vector in candidates
    )
    return nlargest(min(top, len(candidates)), results, key=lambda item: item["similarity"])


# FAISS exact inner-product search over normalized vectors.
async def swift_search_images(target_image: str, image_path: str, config_file: str,
                              db: AsyncSession, method: str, top: int):
    if top <= 0:
        return []
    config = inquiry.load_config(config_file=config_file)
    candidates = await _load_gallery_features(image_path, method, _vector_root(config), db)
    if not candidates:
        return []
    target = await _query_vector(target_image, method, config_file, config)
    images, vectors = zip(*candidates)
    vectors = np.stack(vectors)
    index = faiss.IndexFlatIP(vectors.shape[-1])
    index.add(vectors)
    scores, indices = index.search(target[None, :], k=min(top, index.ntotal))
    return [
        {**images[i], "similarity": float(score)}
        for i, score in zip(indices[0], scores[0])
    ]

# 获取模型
async def fetch_models(db:AsyncSession):
    stmt=select(
        retrieve_model.Models.model
    )
    result=await db.execute(statement=stmt)
    models=result.scalars().all()
    return models