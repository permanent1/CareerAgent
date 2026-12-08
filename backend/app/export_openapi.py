import json

from app.core.config import Settings
from app.main import create_app

if __name__ == "__main__":
    print(json.dumps(create_app(Settings(_env_file=None, app_env="test")).openapi()))
