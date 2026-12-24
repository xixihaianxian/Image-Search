# ImageSearch · 本地以图搜图系统

一个**双端**的图片检索项目：`Python` 后端负责深度学习特征提取与相似度检索，`Electron` 桌面端负责交互界面。选择本地图片库目录 → 后端扫盘生成缩略图并入库 → 选一张查询图 → 用 `VGG16` 或 `OpenCLIP` 特征做相似图片搜索，支持全量相似度搜索与 `FAISS` 快速检索，还支持「框选图片局部区域」进行搜索。

---

## 功能特性

- 📁 **本地图库管理**：选择本地目录，后端递归扫描图片、生成缩略图并入库，支持增量更新。
- 🖼️ **分页浏览**：无限滚动分页展示图库缩略图。
- 💻 **两种特征模型**：`VGG16`（512 维）与 `OpenCLIP ViT-B-32`，后端注册模型列表可扩展。
- 🔍 **两种搜索方式**：
  - `slow`：全量遍历计算余弦相似度排序；
  - `swift`：基于 FAISS `IndexFlatIP` 的快速检索（计算相似度的方法仍然是余弦相似度）。
- ✂️ **框选搜索**：在查询图上框选局部区域，用裁剪后的图像进行检索。
- 🖱️ **图片右键菜单**：放大预览、复制路径、在资源管理器中定位、下载原图。
- 🎛️ **TOP-K 可调**：拖动滑杆设置返回的相似图片数量（0–200）。`slow` 和 `swift` 均受此上限限制，0 直接返回空结果。

---

## 技术栈

|     层     |                          技术                           |
|:----------:|:-------------------------------------------------------:|
|    后端    | FastAPI · SQLAlchemy(async) · SQLite · PyTorch · FAISS  |
|  特征模型  |       VGG16（ImageNet 预训练）· OpenCLIP ViT-B-32       |
|    前端    |      Electron · Vue 3 · Vue Router · electron-vite      |

---

## 目录结构

```
ImageSearch/
├── main.py                        # FastAPI 入口
├── config/
│   └── config.yml                 # 全局配置（权重路径/设备/数据库等）
├── routers/
│   └── retrieve.py                # API 路由层
├── crud/
│   ├── retrieve.py                # 核心业务：入库/缩略图/特征提取/搜索
│   └── inquiry.py                 # 配置加载
├── model/
│   └── retrieve.py                # SQLAlchemy ORM 模型
├── schema/
│   ├── retrieve.py                # Pydantic 请求模型
│   └── response.py                # 统一响应封装
├── utils/
│   ├── database_contrl.py         # 异步 engine/session
│   ├── data_collection.py         # VGG 数据集 / FeatureStripping
│   ├── vgg16_feature_extraction.py
│   └── openclip_feature_extraction.py
├── database/
│   ├── initialize_database.sql    # 建表脚本
│   └── image_search.db            # SQLite 数据库
├── module/                        # 模型权重（被 .gitignore 忽略，需自行准备）
│   ├── vgg16-397923af.pth
│   └── open_clip_model.safetensors
├── upload/                        # 上传的图片与缩略图（运行时生成）
├── vector/                        # 特征向量 .npy（运行时生成）
├── static/                        # 静态资源与文档配图
└── frontend/                      # Electron + Vue 前端
    └── src/
        ├── main/                  # Electron 主进程
        ├── preload/               # contextBridge 桥接
        └── renderer/              # Vue 渲染进程
```

---

## 环境要求

- **Python 3.10+**（依赖 PyTorch，建议 3.10/3.11），项目建议使用 Python 3.11
- **Node.js 22.12+**（前端，建议使用 Node.js 22 LTS）
- **CUDA（可选）**：有 NVIDIA GPU 可加速特征提取，无则自动回退 CPU，需要在config.yml文件中设置`device: cpu`

---

## 快速开始

### 1. 安装后端依赖

- `clone`项目
  
  ```bash
  # clone master分支
  git clone -b upgrade https://github.com/xixihaianxian/Image-Search.git
  ```

- 项目提供了对应的 `requirements.txt`，请按需安装（建议使用虚拟环境）：

  ```bash
  # 创建虚拟环境
  conda create -n imagesearch python=3.11

  # 激活环境
  conda activate imagesearch

  # 下载所需的库
  pip install -r requirements.txt
  
  # 初始化数据库
  cd database
  python initialize_database.sql
  ```

  ```bash
  # 查看cuda版本
  nvidia-smi

  # CUDA 12.8：先装匹配的 PyTorch wheel，再执行上面的 requirements 安装
  pip install torch==2.11.0+cu128 torchvision==0.26.0+cu128 --index-url https://download.pytorch.org/whl/cu128

  # 纯 CPU：改用下列命令，并将 config/config.yml 的 device 设为 cpu
  pip install torch==2.11.0+cpu torchvision==0.26.0+cpu --index-url https://download.pytorch.org/whl/cpu
  ```

  > `faiss-cpu` 可替换为 `faiss-gpu`（需匹配 CUDA 版本）。`torch`/`torchvision` 建议按官方指引安装对应 CUDA 版本。

  [torch下载地址](https://pytorch.org/get-started/locally)，根据自身cuda版本下载对应的版本

### 2. 准备模型权重

`module/` 目录下的权重文件被 `.gitignore` 忽略，需自行准备两个文件：

- `module/vgg16-397923af.pth` —— torchvision 的 VGG16 ImageNet 权重；[vgg16权重下载地址](https://download.pytorch.org/models/vgg16-397923af.pth)
- `module/open_clip_model.safetensors` —— OpenCLIP `ViT-B-32` 的 `laion2B-s34B-b79K` 权重（对应配置项 `model_tag: laion/CLIP-ViT-B-32-laion2B-s34B-b79K`）。[laion/CLIP-ViT-B-32-laion2B-s34B-b79K参数下载地址](https://huggingface.co/laion/CLIP-ViT-B-32-laion2B-s34B-b79K)

> VGG16 权重不放在本地时，可将 `config/config.yml` 中的 `weight_path` 置空，代码会回退为在线下载 `VGG16_Weights.IMAGENET1K_V1`。

### 3. 初始化数据库

表结构通过 SQL 脚本手动创建:

```bash
sqlite3 database/image_search.db < database/initialize_database.sql
```

该脚本会创建 `folders`、`images`、`imagefeatures`、`models` 四张表，并预置 `vgg16`、`openclip` 两个模型记录。

### 4. 启动后端

```bash
fastapi dev
```

> 前端写死了后端地址 `http://127.0.0.1:8000`，请保持端口一致。

### 5. 启动前端

```bash
cd frontend
npm install
npm run dev
```

开发模式启动后，首页会检测后端连通状态，绿色圆点表示已连接。

---

## Docker 部署（仅后端）

Electron 仍在宿主机运行，Docker Compose 在 Linux 容器里运行 FastAPI，默认使用 **CPU**。它只发布 `127.0.0.1:8000`，不适合直接对外网提供服务。启动前请确保 `module/` 已有两份模型权重，且宿主机的 8000 端口未被本地 FastAPI 占用。

在项目根目录运行（Windows PowerShell）：

```powershell
$env:IMAGESEARCH_HOST_GALLERY = 'E:/Photos'  # 改成已有的图库根目录，使用绝对路径
docker compose up -d --build --wait
docker compose ps
```

macOS/Linux 使用 `export IMAGESEARCH_HOST_GALLERY=/absolute/path/to/photos`，再运行相同的 `docker compose` 命令。也可以将 `IMAGESEARCH_HOST_GALLERY=E:/Photos` 写入项目根目录的 `.env`。如需重新执行 Compose 命令，请保持这个变量已设置。

验证后端：浏览器打开 `http://127.0.0.1:8000/retrieve/display/model`，应返回 `vgg16` 和 `openclip`。然后在宿主机打开另一终端，在 `frontend/` 下执行 `npm ci` 和 `npm run dev`。

- 桌面端选的**图库目录**必须是共享根目录或其子目录。原图与模型权重均只读挂载；后端会把宿主机路径映射到 `/app/gallery`，返回结果时再转回宿主机路径。查询图可以在共享目录外，桌面端会在搜索时临时上传该图片。
- SQLite、缩略图、特征向量分别保存在 Compose 命名卷中。启动时自动初始化数据库；`docker compose down` 不删除卷，`down -v` 会删除卷。宿主机已有的数据库或向量不会被导入，首次需重新登记图库、生成特征。
- 不要用同一组数据卷把图库根目录指向另一批图片。要切换整个共享目录，可用另一个 Compose 项目（例如在 `compose` 后加 `-p imagesearch-other`）；也可以在同一个共享根目录下选择不同子目录。
- 构建需要访问 Docker Hub、Debian 软件源、PyPI 和 PyTorch CPU wheel 仓库。启动失败可查看 `docker compose logs backend`；若基础镜像无法拉取，请先检查 Docker Desktop 的代理或网络。

---

## 配置说明（`config/config.yml`）

| 配置项 | 说明 |
|---|---|
| `weight_path` | VGG16 权重路径 |
| `device` | 计算设备，`cuda` 或 `cpu`（无 GPU 时自动回退 CPU） |
| `image_extensions` | 支持的图片扩展名 |
| `gallery_dir` | 上传图片存放目录 |
| `thumbnail.size` | 缩略图最大尺寸（宽 × 高） |
| `database` | 数据库连接与连接池配置 |
| `page_size` | 图库分页每页数量 |
| `vector_dir` | 特征向量存放目录 |
| `open_clip_weight` / `model_tag` | OpenCLIP 权重路径与模型 tag |

---

## 使用流程

1. **进入工作台**：首页点击「进入工作台」。
2. **选择图库目录**：右下角点击「目录」，选择本地图片目录，后端扫盘生成缩略图并入库。
3. **选择查询图**：左侧点击「选择图片」，选中一张图片。
4. **设置参数**：工具栏「方法」选 VGG16 或 OpenCLIP，「搜索」选 slow / swift，滑杆设置 TOP-K。
5. **开始搜索**：点击「开始搜索」，右侧展示相似图片（含相似度百分比）。
6. **框选搜索**（可选）：工具栏「框选」后在查询图上拖动框选局部区域，自动用裁剪图检索。

---

## API 接口

统一前缀 `/retrieve`，响应格式 `{ status, message, data }`。

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/retrieve/get/localImage` | 返回本地图片文件 |
| POST | `/retrieve/upload/local/gallery` | 登记本地目录（扫盘 + 缩略图 + 入库） |
| GET | `/retrieve/display/gallery` | 分页获取图库图片 |
| GET | `/retrieve/select/target` | 登记选中的查询图 |
| GET | `/retrieve/display/model` | 获取已注册的特征方法列表 |
| POST | `/retrieve/generate/features` | 为图库批量提取特征向量 |
| POST | `/retrieve/slow/search/images` | 全量相似度搜索 |
| POST | `/retrieve/swift/search/images` | FAISS 快速搜索 |
| POST | `/retrieve/anchor/box/image` | 框选图片搜索（multipart） |

---

## 数据库设计

- **folders**：已登记的本地目录（`folder_path` 唯一，`indicate` 作为缩略图子目录名）。
- **images**：图片记录（绝对 `path`、`thumbnail_path`、`extension`）。
- **imagefeatures**：特征向量 `.npy` 路径（`model` + `path` 唯一）。
- **models**：注册的特征方法（预置 `vgg16`、`openclip`）。

特征向量以 `.npy` 落盘，目录结构为 `vector/<model>/<folder_id>/<相对路径>.npy`。

新生成的 `imagefeatures.feature` 保存相对于 `vector_dir` 的路径，例如 `vgg16/1/album/photo.jpg.npy`。检索直接使用该字段定位特征文件；文件不存在时，特征生成步骤会重算并更新记录。图库目录和原图路径仍是绝对路径，跨机器移动原图后需重新登记图库。

---

## 注意事项

- 特征向量、上传图片、缩略图、模型权重均在 `.gitignore` 中被忽略，clone 后需重新准备权重并生成特征。
- 首次搜索前需先 `generate/features` 为图库提取特征（前端「开始搜索」会自动先调用）。
- 模型首次使用时加载，后续在同一后端进程中复用，会占用内存或显存。如果在同路径替换权重，需重启后端并重新生成图库特征。
- `slow` 搜索为全量遍历，图库较大时耗时明显；`swift`（FAISS）每次搜索会重建索引，适合图库规模固定的场景。
