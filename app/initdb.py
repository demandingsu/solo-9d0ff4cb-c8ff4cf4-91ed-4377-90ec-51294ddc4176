"""命令行初始化：建表并在空库时写入网页样例。"""
from . import create_app
from .seed import seed_if_empty


def main():
    app = create_app()
    created = seed_if_empty(app)
    print("seeded sample data" if created else "database already initialised")


if __name__ == "__main__":
    main()
