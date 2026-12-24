# ImageSearch · 本地以图搜图

**用一张图片，在自己的图库里找相似图片。** ImageSearch 是一个本地桌面应用：Electron + Vue 3 提供工作台，FastAPI 负责图库扫描、特征提取和相似度检索。登记图库时，原图留在原处，后端只生成缩略图、索引记录和特征向量。

[快速开始](#快速开始) · [使用工作台](#使用工作台) · [配置与数据](#配置与数据) · [常见问题](#常见问题) · [开发与测试](#开发与测试)

## 能做什么

- **浏览本地图库**：递归扫描子目录，生成缩略图，支持滚动分页和补录新增图片。支持 JPG、JPEG、PNG、BMP 和 WebP。
- **整图或局部搜索**：选择一张查询图，也可以框选其中一部分，只用裁剪区域进行检索。
- **切换特征模型**：支持 VGG16（ImageNet 权重）和 OpenCLIP ViT-B-32。
- **查看结果**：按相似度排序，支持放大预览、复制路径、在资源管理器中定位和下载原图。

## 快速开始

后端可以用 **Docker Compose（CPU）** 或 **本地 Python（CPU / CUDA）** 启动，二选一即可。两种方式都在宿主机运行 Electron，使用同一个后端地址 `http://127.0.0.1:8000`。

### 1. 获取项目和模型权重

```sh
git clone -b upgrade https://github.com/xixihaianxian/Image-Search.git
cd Image-Search
```

在仓库根目录创建 `module/`，放入以下权重（仓库不包含权重文件）：

| 模型 | 保存位置 | 下载来源 |
| --- | --- | --- |
| VGG16 | `module/vgg16-397923af.pth` | [下载 ImageNet 权重](https://download.pytorch.org/models/vgg16-397923af.pth) |
| OpenCLIP ViT-B-32 | `module/open_clip_model.safetensors` | [LAION 模型页](https://huggingface.co/laion/CLIP-ViT-B-32-laion2B-s34B-b79K)，下载 `open_clip_model.safetensors` |

### 2. 启动后端（二选一）

#### 方式 A：Docker Compose

需要 Docker Desktop 或 Docker Engine + Compose。项目的 Compose 配置只启动 **CPU 版 FastAPI 后端**，不启动 Electron。请先确认宿主机的 8000 端口未被占用。

在项目根目录运行（PowerShell）：

```powershell
$env:IMAGESEARCH_HOST_GALLERY = 'E:/Photos'  # 换成实际存在的图库根目录

docker compose up -d --build --wait
docker compose ps
```

macOS / Linux 用 `export IMAGESEARCH_HOST_GALLERY='/absolute/path/to/photos'` 设置目录，再执行同样的 `docker compose` 命令。也可以把 `IMAGESEARCH_HOST_GALLERY=E:/Photos` 写进项目根目录的 `.env`，避免每次打开终端都设置一遍。

- 桌面端登记的图库须位于共享根目录内，可以直接选根目录，也可以选子目录。图库和权重均以只读方式挂载。查询图不受此限制：在共享目录外时，桌面端会在搜索时临时上传。
- 数据库、缩略图和向量保存在 Compose 数据卷，数据库会在启动时自动初始化。本地 Python 使用的数据库不会自动导入容器，第一次需要在桌面端登记图库。
- 停止服务用 `docker compose down`，数据卷会保留。**`docker compose down -v` 会删除数据库、缩略图和向量数据，请勿用它做普通重启。** 切换到完全不同的图库根目录时，建议使用独立的 Compose 项目名（如 `docker compose -p imagesearch-other …`），不要复用旧图库的数据卷。

#### 方式 B：本地 Python

建议用 **Python 3.11**，并创建独立环境。以下命令以 Conda 为例，在项目根目录执行：

```sh
conda create -n imagesearch python=3.11
conda activate imagesearch
```

根据设备选择 **一条** PyTorch 安装命令。先装对应的 PyTorch，再装项目依赖：

```sh
# CPU：同时把 config/config.yml 中的 device 设为 cpu
python -m pip install torch==2.11.0+cpu torchvision==0.26.0+cpu --index-url https://download.pytorch.org/whl/cpu

# 或：NVIDIA GPU，且驱动与 CUDA 12.8 版 PyTorch 兼容
python -m pip install torch==2.11.0+cu128 torchvision==0.26.0+cu128 --index-url https://download.pytorch.org/whl/cu128
```

```sh
python -m pip install -r requirements.txt
python -c "from pathlib import Path; Path('upload').mkdir(exist_ok=True)"
python database/init_db.py
python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

`init_db.py` 可以重复运行，不会清空现有记录。不需要安装 `sqlite3` 命令行工具，也不需要用 Python 直接执行 `.sql` 文件。

### 3. 启动桌面端

后端启动后，先访问 `http://127.0.0.1:8000/retrieve/display/model`。返回 `vgg16` 和 `openclip` 说明服务已启动，且能读取模型列表。

另开终端，使用 **Node.js 22.12+**，从项目根目录运行：

```sh
cd frontend
npm ci
npm run dev
```

Electron 首页显示「后端已连接」后，即可进入工作台。

## 使用工作台

1. 点击 **进入工作台 → 目录**，选择图库。首次扫描会生成缩略图；重新登记同一目录可补录新增图片。
2. 点击 **选择图片**，选一张查询图。通过工具栏设置特征模型、搜索方式和 **TOP**。
3. 点击 **开始搜索**。也可以打开 **框选**，在查询图上拖动，松开后用选区检索。

| 搜索方式 | 如何匹配 |
| --- | --- |
| `slow`（默认） | 遍历图库向量，计算余弦相似度，排序后取前 K 张。 |
| `swift` | 使用 FAISS `IndexFlatIP`，对归一化向量做精确检索，返回前 K 张。当前实现每次查询都会构建索引。 |

**TOP-K** 对两种模式及框选搜索都生效，默认 `20`，可设为 `0–200`。它限制的是返回张数，不是相似度阈值；设为 `0` 会显示空结果，不会切回图库预览。

## 配置与数据

主要配置在 [`config/config.yml`](config/config.yml)：

| 配置项 | 用途 |
| --- | --- |
| `device` | `cpu` 或 `cuda`；Compose 默认使用 CPU。 |
| `weight_path` / `open_clip_weight` | 两个模型的权重文件路径。 |
| `image_extensions` / `page_size` | 图库支持的扩展名及分页大小。 |
| `gallery_dir` / `thumbnail.size` | 上传与缩略图目录、缩略图尺寸上限。 |
| `vector_dir` | 特征向量根目录，默认 `vector/`。 |
| `database` | SQLite 连接及连接池选项。 |

本地运行时，SQLite 默认保存在 `database/image_search.db`。其中 `folders`、`images` 保存图库及图片元数据，`models` 保存已注册的模型，`imagefeatures` 保存图片与特征文件的关联。

新生成的 `imagefeatures.feature` 使用相对于 `vector_dir` 的路径，例如 `vgg16/1/album/photo.jpg.npy`。搜索直接用该字段定位向量；文件丢失时，特征生成步骤会重算并更新记录。**这不改变图库目录和原图路径**：如果原图换了位置，应重新登记新目录。

## 常见问题

| 现象 | 怎么处理 |
| --- | --- |
| 首页提示后端未响应 | 先访问 `http://127.0.0.1:8000/ImageSearch`。本地运行时查看后端终端；Compose 部署时运行 `docker compose ps` 和 `docker compose logs backend`。若容器健康但本地请求返回 `502`，检查系统代理是否让 `127.0.0.1` 直连。 |
| Docker Hub 拉取基础镜像超时 | 检查 Docker Desktop 的网络或代理。也可在 PowerShell 设置 `$env:IMAGESEARCH_PYTHON_IMAGE = 'public.ecr.aws/docker/library/python:3.11-slim-bookworm'`，再重新构建。 |
| 第一次搜索比较慢 | 需要加载权重，并为缺少特征的图库图片做推理。后续搜索会复用同一后端进程已加载的模型，模型会占用内存或显存。 |
| 同一路径换了图片，结果还是旧的 | 增量处理会补录新增图片，但不会自动识别同路径替换或清理已删除图片；更新这类图库后，需要重新建立对应索引和特征。更换权重后也需要重启后端并重新生成对应模型的特征。 |

## 开发与测试

- **桌面端**：[`frontend/`](frontend/) 使用 Electron、Vue 3、Vue Router 和 electron-vite。
- **后端入口**：[`main.py`](main.py) 创建 FastAPI 应用；[`routers/retrieve.py`](routers/retrieve.py) 定义接口，启动后可用 `http://127.0.0.1:8000/docs` 查看请求参数和响应结构。
- **检索实现**：[`crud/retrieve.py`](crud/retrieve.py) 负责图库扫描、向量生成与排序；[`utils/inference_models.py`](utils/inference_models.py) 负责模型复用。
- **数据库与部署**：[`database/`](database/) 包含初始化脚本；[`Dockerfile`](Dockerfile) 构建后端镜像，[`compose.yaml`](compose.yaml) 定义挂载、端口和数据卷。

安装后端依赖后，从项目根目录运行回归测试。若刚克隆仓库，先按本地启动步骤创建 `upload/`：

```sh
python -m unittest discover -s tests -v
```

在 `frontend/` 下用 `npm run build` 构建桌面端，用 `npm start` 预览构建结果。
