from fastapi import APIRouter,UploadFile,File,Form,Depends,status
from schema import retrieve as schema_retrieve, response as schema_response
from fastapi.responses import FileResponse
from pathlib import Path
from crud import retrieve as crud_retrieve,inquiry
from typing import List
from utils import database_contrl
from sqlalchemy.ext.asyncio import AsyncSession
from urllib.parse import quote
from fastapi.exceptions import HTTPException

router = APIRouter(prefix="/retrieve",tags=["retrieve"])

@router.get("/get/localImage")
async def get_local_images(image:str):
    image_path = Path(image)
    return FileResponse(path=image_path)

# 直接映射（导致内存压力）
@router.post("/log/local/gallery")
async def log_gallery(folder:schema_retrieve.LocalDir):
    # folder为计算机完整路径
    folder=folder.folder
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
    response=await crud_retrieve.loading_image(images=images,config_path=str(config_path),folder=folder)
    return schema_response.success_response(
        message="success",
        data=[item.model_dump(by_alias=True) for item in response]
    )

# 后端加载缩略图，不需要对原图进行迁移
@router.post("/upload/local/gallery")
async def upload_local_gallery(folder:schema_retrieve.LocalDir,db:AsyncSession=Depends(database_contrl.get_db)):
    # folder为计算机完整路径
    folder=folder.folder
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
    images=await crud_retrieve.fetch_images(folder=folder,page=page,page_size=page_size,db=db)
    if images is None:
        return schema_response.success_response(
            message="No more pictures!"
        )
    else:
        images=list(map(lambda item: schema_retrieve.DetailImageInfo.model_validate(item),images))
        return schema_response.success_response(
            message="success",
            data=images,
        )

# 展示选择的图片
@router.get("/select/target")
async def select_target(image_path:str):
    image_path = Path(image_path)
    name=image_path.name
    image_url=f"/retrieve/get/localImage?image={quote(str(image_path))}"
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
    image_path=image_collection.image_path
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
    target_image=image_collection.target_image
    method=image_collection.method.lower()
    models=await crud_retrieve.fetch_models(db=db)
    # 判断模型是否注册
    if method not in models:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Unsupported method: {method}")
    image_path=image_collection.image_path
    config_file=Path(__file__).parent.parent.joinpath("config","config.yml")
    result=await crud_retrieve.slow_search_images(
        target_image=target_image,
        image_path=image_path,
        method=method,
        top=image_collection.top,
        db=db,
        config_file=config_file
    )
    return schema_response.success_response(
        message="success",
        data=result,
    )

@router.post("/swift/search/images")
async def swift_search_images(image_collection:schema_retrieve.ImageCollection,db:AsyncSession=Depends(database_contrl.get_db)):
    target_image = image_collection.target_image
    method = image_collection.method.lower()
    top = image_collection.top
    image_path=image_collection.image_path
    models = await crud_retrieve.fetch_models(db=db)
    if method not in models:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Unsupported method: {method}")
    config_file = Path(__file__).parent.parent.joinpath("config", "config.yml")
    result=await crud_retrieve.swift_search_images(
        target_image=target_image,
        image_path=image_path,
        config_file=config_file,
        method=method,
        top=top,
        db=db
    )
    return schema_response.success_response(
        message="success",
        data=result,
    )

@router.post("/anchor/box/image")
async def anchor_box_image(anchor:UploadFile=File(...),method:str=Form(...),top:int=Form(..., ge=0),image_path:str=Form(...),search_model:str=Form(...),db:AsyncSession=Depends(database_contrl.get_db)):
    search_model=search_model.lower()
    if search_model not in {"slow", "swift"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Unsupported search model: {search_model}")
    if top == 0:
        return schema_response.success_response(message="success", data=[])
    anchor_image=anchor.file
    # 获取文件名称
    anchor_name=anchor.filename
    # 临时文件路径
    anchor_path=Path(__file__).parent.parent.joinpath("static",anchor_name)
    # 写入临时文件
    anchor_path.write_bytes(anchor_image.read())
    method=method.lower()
    image_collection=schema_retrieve.ImageCollection(
        target_image=str(anchor_path),
        image_path=image_path,
        top=top,
        method=method,
    )
    await generate_features(image_collection=image_collection,db=db)
    if search_model == "swift":
        result=await swift_search_images(image_collection=image_collection,db=db)
    else:
        result=await slow_search_images(image_collection=image_collection,db=db)
    return schema_response.success_response(
        message="success",
        data=result,
    )