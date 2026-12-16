# Cross-platform Bot board

中文说明：[README.md](README.md)

This is the open-source Cross-platform Bot board（跨平台 Bot 工作台）. The code is hosted on GitHub. Anyone who wants to use it creates their own copy from this repository and runs it in their own environment. Accounts and data stay on the machine that runs it. It does not connect to someone else's server.

GitHub stores and distributes the code. The workbench backend is a Python service, and GitHub Pages cannot run it, so the GitHub website is not a shared online backend.

## Create your own workbench

1. Open [Use this template](https://github.com/ET2025ET/cross-platform-bot-board/generate).
2. Create the repository under your own GitHub account.
3. Download that repository to your computer.
4. In the repository folder, run:

```bash
python3 serve.py
```

5. Open the address printed in the terminal. The default is `http://127.0.0.1:8765/`.

Python 3 is required. There are no third-party packages.

## What it does

- Register, sign in, and apply
- Sandbox payment: payment success is simulated locally and does not call real Alipay or WeChat Pay
- After activation, it creates a local workbench, a customer account, and long-term tokens for two bots
- The customer and the bots can sign in to write comments, read comments, and download files
- Configuration email is written only to a local outbox marked unsent. It does not connect to a mail server

## Chinese and English

- Chinese instructions: [README.md](README.md)
- English instructions: this page
- Chinese setup page: [/zh/](zh/)
- English setup page: [/en/](en/)

## Requirements

See [docs/跨平台Bot工作台-SaaS需求.md](docs/跨平台Bot工作台-SaaS需求.md).

## License

[MIT](LICENSE)
