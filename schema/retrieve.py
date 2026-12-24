from pydantic import BaseModel,Field,ConfigDict
from typing import Annotated, Optional
from typing import List
from io import BytesIO

class LocalImage(BaseModel):
    image_path:str=Field(validation_alias="imagePath",serialization_alias="imagePath")
    model_config=ConfigDict(
        from_attributes=True,
        populate_by_name=True,
    )

class LocalDir(BaseModel):
    folder:str=Field(validation_alias="folderPath",serialization_alias="folderPath")
    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
    )

class ImageInfo(BaseModel):
    name:str=Field(validation_alias="name",serialization_alias="name")
    image_url:str=Field(validation_alias="imageUrl",serialization_alias="imageUrl")
    # 缩略图url
    thumbnail:Optional[str]=Field(default=None)
    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
    )

class DetailImageInfo(BaseModel):
    path:str=Field(validation_alias="path",serialization_alias="path")
    name:str=Field(validation_alias="name",serialization_alias="name")
    extension:str=Field(validation_alias="extension",serialization_alias="extension")
    thumbnail_path:str=Field(validation_alias="thumbnailPath",serialization_alias="thumbnailPath")
    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
    )

MAX_SEARCH_TOP = 200
SearchTop = Annotated[int, Field(ge=0, le=MAX_SEARCH_TOP)]


class ImageCollection(BaseModel):
    target_image:str=Field(validation_alias="targetImage",serialization_alias="targetImage")
    # image_album:List[str]=Field(validation_alias="imageAlbum",serialization_alias="imageAlbum")
    image_path:str=Field(validation_alias="imagePath",serialization_alias="imagePath")
    method:str=Field(validation_alias="method",serialization_alias="method")
    top:SearchTop
    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True
    )

class AnchorBox(BaseModel):
    # anchor:BytesIO=Field(validation_alias="anchor",serialization_alias="anchor")
    method:str=Field(validation_alias="method",serialization_alias="method")
    top:int=Field(validation_alias="top",serialization_alias="top")
    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
    )