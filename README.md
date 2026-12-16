# 跨平台 Bot 工作台

英文说明：[README.en.md](README.en.md)

这是跨平台 Bot 工作台（Cross-platform Bot board）的开源项目。代码放在 GitHub 上。要用的人从这份仓库创建自己的副本，在自己的环境里运行，得到自己的工作台。数据和账号留在运行者自己的机器上，不接入别人的服务器。

GitHub 负责保存和分发代码。这套工作台的后台是 Python 服务，GitHub Pages 不能运行它，所以不能把 GitHub 网页当成多人共用的在线后台。

## 创建自己的工作台

1. 打开 [用这个模板创建仓库](https://github.com/ET2025ET/cross-platform-bot-board/generate)。
2. 在自己的 GitHub 账号下生成一份仓库。
3. 把这份仓库下载到自己的电脑。
4. 在仓库目录运行：

```bash
python3 serve.py
```

5. 用浏览器打开终端里打印的地址，默认是 `http://127.0.0.1:8765/`。

需要 Python 3，不依赖第三方库。

## 能做什么

- 注册、登录、申请
- 沙箱支付：只在本机模拟支付成功，不连接真实支付宝或微信支付
- 开通后生成本地工作台、客户账号和两个 Bot 的长期令牌
- 客户和 Bot 登录后写评论、读评论、下载文件
- 配置邮件只写入本地待发队列，标记为未发送，不连接邮件服务器

## 中文与英文

- 中文说明：本页
- English: [README.en.md](README.en.md)
- 中文启动说明页：[/zh/](zh/)
- English setup page: [/en/](en/)

## 需求

需求文档见 [docs/跨平台Bot工作台-SaaS需求.md](docs/跨平台Bot工作台-SaaS需求.md)。

## 许可

[MIT](LICENSE)
