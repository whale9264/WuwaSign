# 库街区签到助手（WuwaSign）

一个 Windows 本地绿色小工具：用你自己的库街区账号，一次完成**鸣潮福利中心月度签到**、**库街区社区签到**和**每日浏览 / 点赞 / 分享任务**。单文件 EXE、带图形界面，不联网到任何第三方服务器、不写注册表、不需要安装。

> **运行平台**：本程序目前只支持 Windows 系统，实机测试为 Windows 11 系统。

> 仅支持**鸣潮**（gameId=3），不包含战双（PGR）；程序本身不带定时任务，也不含推送通知。

![主界面（截图中的账号信息已打码）](docs/screenshots/01_main_masked.png)

## 截图

| 任务设置 | 登录（短信） | 登录（Token） |
| --- | --- | --- |
| <img src="docs/screenshots/02_settings.png" width="420"> | <img src="docs/screenshots/03_login_sms.png" width="330"> | <img src="docs/screenshots/04_login_token.png" width="330"> |

> 主界面截图中的头像、昵称、手机号、游戏角色名、token、DID 与设备码均已打码；其余截图为空白登录框/设置界面，不含个人信息。

## 功能特性

- **福利中心**：鸣潮月度签到（如「星声×20」）
- **社区签到**：库街区账号级签到
- **每日任务**：浏览帖子 / 点赞 / 分享，执行次数可调
- 重复运行自动识别「今日已签到」并跳过，不重复扣金币
- **可选自动补签**：开启后补签漏签天数（会消耗金币，默认关闭）
- **可选自动执行**：打开程序 5 秒后自动跑一遍，倒计时期间可点击任务或设置取消
- 登录一次长期有效；token 用 Windows DPAPI 加密保存在本机
- 支持命令行 `--run` 供外部计划任务静默调用
- 实时进度条与逐项运行日志

## 下载与运行

到 [Releases](../../releases/latest) 下载 `WuwaSign-v1.0.2-win64.7z`（用 7-Zip 或支持 `.7z` 的解压软件解压），解压后双击 `库街区签到助手.exe` 即可。

- 首次使用时如显示「未登录」，点击右上角「登录账号」登录一次，之后打开程序会自动登录。
- 不需要安装 Python，也不需要管理员权限；整个文件夹可以复制到其他位置使用。
- 换电脑或换 Windows 用户后，`config\account.json` 无法解密，需要删除该文件并重新登录。
- `config\` 目录必须与 EXE 放在一起；发布包内不含任何账号数据。

## 登录方式（二选一）

1. **短信登录**：填入手机号 → 点「获取验证码」（程序自动处理滑块验证）→ 填入收到的短信验证码 → 登录。
2. **Token 登录**：直接使用库街区 App 中当前正在使用的 token，不签发新凭证。

> **重要：同一账号同一时刻只有一个有效凭证。**
> 在手机 App 上重新登录，电脑这边原来的 token 会失效（程序提示「登录已过期」）；反过来在电脑上短信登录，手机 App 也会被顶下线。
> 如果想手机与电脑同时使用，请用 **Token 登录**，让两端共用同一个 token。

**如何获取手机上的 token（任选其一，仅用于自己的账号）：**

- 用安卓备份工具备份库街区 App（得到 `库街区(com.kurogame.kjq).bak`），解压后查看 `apps/com.kurogame.kjq/f/mmkv/user_data` 中的 `token` 字段；
- 或在备份目录中搜索以 `eyJhbGciOiJIUzI1NiJ9` 开头的字符串；
- 或用抓包工具抓取库街区 App 自己的请求头中的 `token` 字段。

**登录后**，账号卡片会显示 token、DID（设备唯一标识 `distinct_id`）与设备码（`devcode`，40 位十六进制），各自带「复制」按钮。DID 与设备码由本程序在本机随机生成并固定保存，服务端不校验其与设备的绑定。

## 每日任务与设置

点击「开始执行任务」，程序依次执行：

1. 游戏签到奖励：鸣潮福利中心月度签到
2. 社区签到：库街区账号级签到
3. 库街区每日任务：浏览帖子 / 点赞 / 分享

点击「任务设置」可以：

- 勾选 / 取消要执行的任务（社区签到、游戏签到奖励、浏览帖子、点赞、分享）
- 调整浏览篇数、点赞次数、分享次数（默认 3 / 5 / 1）
- 开启「自动补签漏签天数」（消耗金币，默认关闭）
- 开启「打开程序 5 秒后自动执行」；倒计时 5 秒内点击「开始执行任务」会立即执行，点击「任务设置」或「切换账号」会取消本次自动执行

设置保存在 `config\settings.json`，下次打开自动生效。

## 命令行调用

供外部计划任务等调度器使用，不弹出界面执行一次：

```
库街区签到助手.exe --run
```

| 退出码 | 含义 |
| --- | --- |
| `0` | 成功 |
| `1` | 异常 |
| `2` | 未登录 |
| `3` | 登录已过期 |

运行结果写入 `logs\当天日期.log`。程序自身不带定时器，请自行用 Windows 任务计划程序或其它工具调度。

## 文件与数据

| 路径 | 说明 |
| --- | --- |
| `库街区签到助手.exe` | 主程序（单文件，约 67 MB） |
| `config\account.json` | 账号信息；token 经 Windows DPAPI 加密，仅当前电脑的当前 Windows 用户可解密（首次登录后生成） |
| `config\settings.json` | 任务开关与次数设置 |
| `logs\` | 每日运行日志，自动保留最近 14 天 |
| `app.ico` | 程序图标（已内嵌进 EXE，可保留） |

数据与隐私：

- 只访问 `api.kurobbs.com`、`gcaptcha4.geetest.com`、`static.geetest.com`
- 不向任何第三方服务器上传账号或任务数据
- 请勿分享含 `config\account.json` 的目录或将其提交到版本库

## 常见问题

- **提示「登录已过期」**：在手机 App 退出登录、修改密码或长时间不活跃都可能导致 token 失效，重新登录一次即可。
- **双击没反应**：多为杀毒软件拦截，为程序目录添加信任即可。
- **换电脑**：复制整个文件夹，但需删除 `config\account.json` 后重新登录（加密数据绑定当前电脑与用户）。
- **想同时用手机 App**：请使用 Token 登录并共用同一 token，避免在任一端重新登录。
- **重复运行会重复签到吗？** 已签到的项目会自动识别并跳过；补签功能默认关闭，开启后才会消耗金币补签。

## 从源码运行与构建

环境：Windows + Python 3.12（>= 3.10 即可）。

```bat
pip install -r requirements.txt pyinstaller
python main.py
```

依赖见 `requirements.txt`：`requests`、`pycryptodome`（极验 AES/RSA 加密）、`opencv-python`（滑块缺口识别）、`numpy`。

打包（Windows）：

```bat
python -m PyInstaller --noconfirm --clean --onefile --windowed ^
  --name "库街区签到助手" --icon "app.ico" --add-data "app.ico;." ^
  --exclude-module matplotlib --exclude-module scipy --exclude-module pandas ^
  --exclude-module PyQt5 --exclude-module PySide6 --exclude-module IPython ^
  --exclude-module pytest main.py
```

源码结构：

| 路径 | 作用 |
| --- | --- |
| `main.py` | 入口、参数解析、自检 |
| `wuwa/client.py` | 库街区接口客户端 |
| `wuwa/login.py` | 短信 / Token 登录 |
| `wuwa/geetest.py` | 极验 4 滑块验证处理 |
| `wuwa/signin.py` | 福利中心 / 社区签到 / 每日任务 |
| `wuwa/ui.py` | Tkinter 图形界面 |
| `wuwa/config.py` | 配置、账号加密保存、路径 |
| `app.ico` | 图标 |

## 版本

当前版本：**v1.0.2**（仅鸣潮，已移除战双相关逻辑）。

## 免责声明

本项目仅供学习交流与个人账号的日常签到使用，与库街区 / 库洛游戏官方无关。请遵守平台用户协议与使用规则；使用本工具产生的一切后果由使用者自行承担。项目不提供绕过验证码、风控或付费的能力。

本项目涉及的名称、商标、图标、界面截图等知识产权归各自权利人所有。**如有侵权，请及时通过 GitHub Issues 联系，我们将在核实后第一时间处理或删除相关内容。**

如在使用中遇到 Bug 或有改进建议，欢迎通过 [GitHub Issues](https://github.com/whale9264/WuwaSign/issues) 提交反馈。
