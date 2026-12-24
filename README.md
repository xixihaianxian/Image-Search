# ImageSearch · 本地以图搜图

ImageSearch 是一个本地桌面应用：用 Electron + Vue 3 浏览图库，用 FastAPI + PyTorch 提取图像特征，再按相似度返回结果。原图留在你的目录里，应用只登记路径，并在项目内保存缩略图和特征向量。当前分支通过本机分别启动后端和桌面端，不提供 Docker 部署。

## 快速开始（Windows PowerShell）

以下命令从项目根目录执行。建议使用 **Python 3.11** 和 **Node.js 22.12 或更新版本**，并为后端创建独立的 Python 环境。前后端需要运行在能访问同一图库路径的机器上。

### 1. 初始化数据库

```powershell
python database/init_db.py
```

只用 Python 标准库，不需要安装 `sqlite3` 命令行工具或后端依赖。默认创建 `database/image_search.db`，建立 `folders`、`images`、`imagefeatures`、`models` 四张表，并注册 `vgg16` 和 `openclip`。可重复运行，不会清空已有数据。若使用 `--db-path` 初始化其他文件，同时更新 `config/config.yml` 中的 `database.database_url`，确保后端连接到同一文件。

### 2. 安装后端依赖

以下两种方式任选其一：

**NVIDIA GPU（CUDA 12.8 版 PyTorch，匹配仓库依赖）**

```powershell
python -m pip install -r requirements.txt --extra-index-url https://download.pytorch.org/whl/cu128
```

**仅使用 CPU**

```powershell
python -m pip install torch==2.11.0 torchvision==0.26.0 --index-url https://download.pytorch.org/whl/cpu
$requirements = Get-Content requirements.txt | Where-Object { $_ -and $_ -notmatch '^(torch|torchvision)==' }
python -m pip install $requirements
```

`requirements.txt` 中锁定了 CUDA 版 PyTorch。安装 CPU 版后不要再直接执行 `pip install -r requirements.txt`。如果要选其他构建，请参考 [PyTorch 官方版本安装说明](https://pytorch.org/get-started/previous-versions/#v2110)。

### 3. 配置设备与模型权重

使用 [`config/config.yml`](config/config.yml)，也可参考 [`config/config.example.yaml`](config/config.example.yaml)。CPU 环境请明确设置 `device: cpu`；使用 CUDA 时设置 `device: cuda`。

默认从 `module/` 读取权重，仓库不包含这些文件。可先只准备自己要使用的模型：

| 模型 | 默认权重文件 | 配置项 |
| --- | --- | --- |
| VGG16（ImageNet） | [`module/vgg16-397923af.pth`](https://download.pytorch.org/models/vgg16-397923af.pth) | `weight_path` |
| OpenCLIP ViT-B-32（LAION `laion2B-s34B-b79K`） | `module/open_clip_model.safetensors`（从[模型仓库](https://huggingface.co/laion/CLIP-ViT-B-32-laion2B-s34B-b79K)下载同名文件） | `open_clip_weight` |

`database.database_url` 默认使用 `sqlite+aiosqlite:///./database/image_search.db`；`gallery_dir`、`vector_dir` 分别默认为 `upload` 和 `vector`。建议保留默认缩略图目录，因为后端通过 `/upload` 提供其中的文件。

### 4. 启动后端和桌面端

在项目根目录启动后端：

```powershell
python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

另开一个终端，从项目根目录启动桌面端：

```powershell
cd frontend
npm ci
npm run dev
```

桌面端默认连接 `http://127.0.0.1:8000`。首页连接指示灯变绿后即可进入工作台。后端用于本机访问，不要直接暴露到公网或不受信任的网络。

## 使用方法

1. 进入工作台，点击「目录」选择本地图库，等待缩略图生成后即可滚动浏览。
2. 点击「选择图片」，在「方法」中选择 VGG16 或 OpenCLIP，再选择搜索模式：
   - `slow`：逐个计算余弦相似度，返回排序后的结果。
   - `swift`：用 FAISS `IndexFlatIP` 查询归一化向量。目前每次查询都会重建索引。
3. 用 TOP 滑杆设置下次搜索最多返回多少张图片（0–200，设为 0 时不返回图片）。普通搜索和框选搜索都应用这个设置。点击「开始搜索」。首次使用某个模型时会先为图库生成特征，耗时取决于图片数量和设备。也可打开「框选」，拖出选区后用裁剪图搜索。

## 重建数据库或移动项目

- **重建数据库**：先停止后端，需要保留旧记录时先备份。删除旧数据库后重新执行 `python database/init_db.py`，启动后端，在工作台重新选择图库并执行一次搜索。即使旧 `.npy` 文件还在，缺少数据库记录的特征也会重新生成；不必为了重建数据库而删除 `vector/`，也不需要删除原图。
- **重命名或移动项目目录**：`imagefeatures.feature` 保存的是相对于 `vector_dir` 的路径，例如 `vgg16/1/子目录/photo.jpg.npy`。如果 `vector/` 随项目一起移动，原图库路径没变，就不需要修改这些特征记录。若继续使用旧数据库，首次通过工作台用相应模型搜索时，旧的绝对特征路径会随特征重新生成而更新。
- `folders.folder_path` 和 `images.path` 仍保存原图库的本地路径。如果移动了图库本身（包括放在项目目录内的图库），请在工作台重新选择新路径。

## 代码入口

| 路径 | 用途 |
| --- | --- |
| [`database/init_db.py`](database/init_db.py)、[`database/initialize_database.sql`](database/initialize_database.sql) | 创建 SQLite 数据库和登记模型 |
| [`main.py`](main.py)、[`routers/retrieve.py`](routers/retrieve.py) | FastAPI 入口和 `/retrieve` 接口；启动后可在 `/docs` 查看接口 |
| [`crud/retrieve.py`](crud/retrieve.py) | 图库扫描、缩略图、特征入库和相似度搜索 |
| [`frontend/`](frontend/) | Electron 主进程、IPC 桥接和 Vue 工作台 |
