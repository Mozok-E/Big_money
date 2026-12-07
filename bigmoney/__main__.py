"""Запуск: python -m bigmoney [--port 8000]"""
import argparse

import uvicorn

parser = argparse.ArgumentParser(description="Сервер гри Big Money")
parser.add_argument("--host", default="0.0.0.0")
parser.add_argument("--port", type=int, default=8000)
parser.add_argument("--reload", action="store_true", help="перезапуск при зміні коду")
args = parser.parse_args()
uvicorn.run("bigmoney.server:app", host=args.host, port=args.port, reload=args.reload)
