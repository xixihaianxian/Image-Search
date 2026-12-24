from fastapi import APIRouter,UploadFile,File,Form,Depends,status
from schema import retrieve as schema_retrieve, response as schema_response
from fastapi.responses import FileResponse
from pathlib import Path
from crud import retrieve as crud_retrieve,inquiry
from tempfile import TemporaryDirectory
from typing import List
from shutil import copyfileobj
from utils.gallery_paths import gallery_paths
from utils import database_contrl
from sqlalchemy.ext.asyncio import AsyncSession
from urllib.parse import quote
from fastapi.exceptions import HTTPException

router = APIRouter(prefix="/retrieve",tags=["retrieve"])


def server_path(value: str, *, directory: bool = False) -> Path:
    if gallery_paths is None:
        return Path(value)
    try:
        path = gallery_paths.to_server(value)
    except (ValueError, OSError, RuntimeError):
        raise HTTPException(status_code=400, detail="Select a path inside IMAGESEARCH_HOST_GALLERY.") from None
    if not (path.is_dir() if directory else path.is_file()):
        raise HTTPException(status_code=404, detail="Path not found in the mounted gallery.")
    return path


def search_response(result):
    if gallery_paths is not None:
        for row in result:
            if row.get("image"):
                row["image"] = gallery_paths.to_host(row["image"])
    return schema_response.success_response(message="success", data=result)

@router.get("/get/localImage")
async def get_local_images(image:str):
    return FileResponse(path=server_path(image))

# 直接映射（导致内存压力）
@router.post("/log/local/gallery")
async def log_gallery(folder:schema_retrieve.LocalDir):
    # folder为计算机完整路径
    folder=str(server_path(folder.folder, directory=True))
    config_path=Path(__file__).parent.parent.joinpath("config","config.yml")
    images=await crud_retrieve.fetch_image_from_folder(folder=folder,config_path=config_path)
    images=list(map(lambda item: item.model_dump(by_alias=True), images))
    return schema_response.success_response(
        message="success",
        data=images
    )

# 纯后端加载
@router.post("/upload/gallery")
async def upload_gallery(images:List[UploadFile]=File(...),folder:str=Form(...)):
    config_path = Path(__file__).parent.parent.joinpath("config", "config.yml")
    if gallery_paths is not None and (folder in {"", ".", ".."} or any(c in folder for c in ('/', '\\', '\x00'))):
        raise HTTPException(status_code=400, detail="Upload folder must be a single directory name.")
    response=await crud_retrieve.loading_image(images=images,config_path=str(config_path),folder=folder)
    return schema_response.success_response(
        message="success",
        data=[item.model_dump(by_alias=True) for item in response]
    )

# 后端加载缩略图，不需要对原图进行迁移
@router.post("/upload/local/gallery")
async def upload_local_gallery(folder:schema_retrieve.LocalDir,db:AsyncSession=Depends(database_contrl.get_db)):
    # folder为计算机完整路径
    folder=str(server_path(folder.folder, directory=True))
    config_path = Path(__file__).parent.parent.joinpath("config", "config.yml")
    thumbnail_dir=await crud_retrieve.add_folder_data(folder=folder,db=db)
    await crud_retrieve.loging_folder_images(thumbnail_dir=thumbnail_dir,folder=folder,db=db,config_path=config_path)
    return schema_response.success_response(
        message="success",
    )

@router.get("/display/gallery")
async def display_gallery(folder:str,page:int,db:AsyncSession=Depends(database_contrl.get_db)):
    config_path = Path(__file__).parent.parent.joinpath("config", "config.yml")
    config=inquiry.load_config(config_file=config_path)
    page_size=config["page_size"]
    folder=str(server_path(folder, directory=True))
    images=await crud_retrieve.fetch_images(folder=folder,page=page,page_size=page_size,db=db)
    if images is None:
        return schema_response.success_response(
            message="No more pictures!"
        )
    else:
        images=[schema_retrieve.DetailImageInfo.model_validate(item) for item in images]
        if gallery_paths is not None:
            for item in images:
                item.path = gallery_paths.to_host(item.path)
        return schema_response.success_response(
            message="success",
            data=images,
        )

# 展示选择的图片
@router.get("/select/target")
async def select_target(image_path:str):
    name=server_path(image_path).name
    image_url=f"/retrieve/get/localImage?image={quote(image_path)}"
    image_info=schema_retrieve.ImageInfo(
        name=name,
        image_url=image_url,
    )
    return schema_response.success_response(
        message="success",
        data=image_info,
    )

# 模型展示
@router.get("/display/model")
async def display_model(db:AsyncSession=Depends(database_contrl.get_db)):
    models=await crud_retrieve.fetch_model(db=db)
    return schema_response.success_response(
        message="success",
        data=models,
    )

# 搜索图片
@router.post("/generate/features")
async def generate_features(image_collection:schema_retrieve.ImageCollection,db:AsyncSession=Depends(database_contrl.get_db)):
    config_file=Path(__file__).parent.parent.joinpath("config","config.yml")
    image_path=str(server_path(image_collection.image_path))
    method=image_collection.method.lower()
    if method == "vgg16":
        await crud_retrieve.vgg16_image_feature_vector(image_path=image_path,config_file=config_file,db=db)
    elif method == "openclip":
        await crud_retrieve.openclip_image_feature_vector(image_path=image_path,config_file=config_file,db=db)
    else:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Unsupported method: {method}")
    return schema_response.success_response(
        message="success"
    )

@router.post("/slow/search/images")
async def slow_search_images(image_collection:schema_retrieve.ImageCollection,db:AsyncSession=Depends(database_contrl.get_db)):
    return await run_search(image_collection, db, swift=False)


@router.post("/swift/search/images")
async def swift_search_images(image_collection:schema_retrieve.ImageCollection,db:AsyncSession=Depends(database_contrl.get_db)):
    return await run_search(image_collection, db, swift=True)


async def run_search(image_collection, db, *, swift, uploaded_target=None):
    if image_collection.top == 0:
        return search_response([])
    target_image=str(uploaded_target or server_path(image_collection.target_image))
    method=image_collection.method.lower()
    models=await crud_retrieve.fetch_models(db=db)
    # 判断模型是否注册
    if method not in models:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Unsupported method: {method}")
    image_path=str(server_path(image_collection.image_path))
    config_file=Path(__file__).parent.parent.joinpath("config","config.yml")
    search = crud_retrieve.swift_search_images if swift else crud_retrieve.slow_search_images
    result = await search(target_image=target_image, image_path=image_path, method=method,
                          db=db, config_file=config_file, top=image_collection.top)
    return search_response(result)

@router.post("/anchor/box/image")
async def anchor_box_image(anchor:UploadFile=File(...),method:str=Form(...),top:int=Form(..., ge=0, le=schema_retrieve.MAX_SEARCH_TOP),image_path:str=Form(...),search_model:str=Form(...),db:AsyncSession=Depends(database_contrl.get_db)):
    search_model=search_model.lower()
    if search_model not in {"slow", "swift"}:
        raise HTTPException(status_code=400, detail=f"Unsupported search model: {search_model}")
    image_collection=schema_retrieve.ImageCollection(
        target_image="",
        image_path=image_path,
        top=top,
        method=method,
    )
    if top == 0:
        return search_response([])
    with TemporaryDirectory(prefix="imagesearch-query-") as temp_dir:
        anchor_path=Path(temp_dir) / "query-image"
        with anchor_path.open("wb") as target:
            copyfileobj(anchor.file, target)
        await generate_features(image_collection=image_collection, db=db)
        return await run_search(image_collection, db, swift=search_model == "swift", uploaded_target=anchor_path)
