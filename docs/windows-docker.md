# Windows 上的 D 盘部署

当前配置使用仓库的上级目录作为共同根目录。示例目录结构如下。

```text
D:\lenovo\Documents\Codex\
  HypothesisLab-Personal\
    .local\ollama\models\       本机模型，容器复用
    .local\workspace\           Python 原生版项目库
    scripts\desktop.ps1         启动与备份
  DockerData\
    installer\                  安装包和安装入口
    wsl\                        Docker Desktop 的 Linux 虚拟磁盘
    workspace\                  Web 文件挂载
    backups\                    PostgreSQL 备份
```

## 首次安装

本机准备好的 Install-Docker-D.cmd 和安装包都在 DockerData 的 installer 目录。双击该入口会复核签名与 SHA256，调用官方用户级安装器，指定 WSL 2 数据根目录。按安装向导完成设置。首次启动时请自行阅读许可。应用本身、快捷方式及用户偏好可能保存在 Windows 用户目录中。仅建好文件夹不会改变已经安装的 Docker 的数据位置。

在另一台机器上使用时，从 [Docker 官方 Windows 安装说明](https://docs.docker.com/desktop/setup/install/windows-install/) 下载 x86_64 安装包。先确认项目位于 D 盘，当前目录为项目根目录。以下命令针对尚未安装的电脑。

```powershell
wsl --version
wsl --status
$parent = Split-Path -Parent (Get-Location).Path
$root = Join-Path $parent 'DockerData'
$disk = Join-Path $root 'wsl'
New-Item -ItemType Directory -Force -Path $disk
$exe = Join-Path $root 'installer\Docker Desktop Installer.exe'
$sig = Get-AuthenticodeSignature -LiteralPath $exe
if ($sig.Status -ne 'Valid' -or $sig.SignerCertificate.Subject -notmatch '^CN=Docker Inc,') { throw 'Invalid signature' }
Start-Process -FilePath $exe -Wait -ArgumentList 'install','--user','--backend=wsl-2',('--wsl-default-data-root="' + $disk + '"')
```

## 启动与日常使用

先打开 Docker Desktop，等待 Linux 引擎就绪。停止原生工作台并确认 8000 端口可用。不要让两个 Ollama 进程同时写入同一模型目录。在仓库根目录执行以下命令。

```powershell
.\scripts\desktop.ps1 check
.\scripts\desktop.ps1 up
.\scripts\desktop.ps1 status
```

检查脚本要求当前引擎为本机 Docker Desktop，且指定的 D 盘目录下能找到虚拟磁盘。若检查失败，请先核对磁盘位置。检查通过仅说明指定目录内有磁盘文件，仍应在 Docker Desktop 中核对正在使用的数据位置。部署后访问 [中文工作台](http://127.0.0.1:8000/)。用 Ollama 列表确认已有模型，健康检查应显示 postgres 和 celery。

PostgreSQL 使用 Docker Linux 数据卷 vectors，实际保存在 Docker 数据盘内。模型映射已经下载的目录。原生 PostgreSQL 和 Docker PostgreSQL 使用独立的数据库，切换不会自动导入历史项目。请勿用正在运行的数据库目录直接替换另一个版本的数据卷。

## 备份、升级与故障处理

```powershell
.\scripts\desktop.ps1 backup
.\scripts\desktop.ps1 down
git pull --ff-only
.\scripts\desktop.ps1 up
```

备份使用 pg_dump 自定义格式，在容器中读取目录清单后复制到 DockerData 的 backups，并打印文件哈希。单独保管 .env 及需要保留的原始材料。升级前记录 git rev-parse HEAD。升级失败时保留现有卷，先以旧提交和隔离的新库进行恢复演练。避免使用会删除数据卷的 down -v。当前 [Actions 验收](https://github.com/Renee959/HypothesisLab-Personal/actions/runs/51960275395) 在临时库验证了恢复及记录数。该验证没有访问本机业务数据。
