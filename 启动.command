#!/bin/bash
# 双击运行：在本机起一个只监听 127.0.0.1 的小服务，并自动打开工具页面。
cd "$(dirname "$0")" || exit 1
exec /usr/bin/python3 server.py
