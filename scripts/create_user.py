"""仅供服务器管理员在终端创建内部岗位账号；密码交互输入，客户端不能选择岗位。"""
import argparse
import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.auth import Auth, LoginInput  # noqa: E402
from app.core import ROOT, Account, load_config  # noqa: E402
from app.store import Store  # noqa: E402


def main():
    """读取管理员选择的配置岗位与密码，创建本机账号；错误或重复账号直接失败。"""
    config = load_config()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--account", required=True, choices=[row["id"] for row in config["accounts"]])
    options = parser.parse_args()
    password = getpass.getpass("设置密码（至少 10 字符）：")
    if password != getpass.getpass("再次输入密码："):
        raise ValueError("两次密码不一致")
    LoginInput(username=options.account, password=password)
    store = Store(ROOT / config["app"]["database"])
    store.initialize(config)
    auth = Auth(store, config)
    auth.initialize()
    account = next(row for row in config["accounts"] if row["id"] == options.account)
    auth.create_user(options.account, password, Account.model_validate(account))
    print(f"已创建账号 {options.account}（{account['label']}），请通过系统登录页登录。")


if __name__ == "__main__":
    main()
