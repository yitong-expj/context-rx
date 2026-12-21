#!/usr/bin/env python3
# 版本：1.2 ｜ 更新时间：2026-12-21
"""只检查一个固定来源。输出枚举，不返回键名、原值、路径或解析错误。"""
import argparse
import json
import os
from pathlib import Path
import re
import stat
import sys


# 用户目录或当前项目根，固定相对路径。禁止传入任意文件。
SOURCES = {
    'claude-user': (True, '.claude.json'),
    'claude-local': (True, '.claude.json'),
    'claude-project': (False, '.mcp.json'),
    'claude-settings': (True, '.claude/settings.json'),
    'claude-project-settings': (False, '.claude/settings.json'),
    'claude-local-settings': (False, '.claude/settings.local.json'),
    'codex-user': (True, '.codex/config.toml'),
    'codex-project': (False, '.codex/config.toml'),
}
LIMIT = 2 * 1024 * 1024


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError
    return obj


def invalid(_):
    raise ValueError


def read_config(user, relative):
    # 不跟随项目中的链接，不打开设备或阻塞在管道上。缺少安全打开能力时停止。
    base = Path.home() if user else Path.cwd()
    flags = os.O_RDONLY | os.O_NOFOLLOW
    directory = os.open(base, flags | os.O_DIRECTORY)
    try:
        path = Path(relative)
        if path.parent != Path('.'):
            parent = os.open(path.parent, flags | os.O_DIRECTORY, dir_fd=directory)
            os.close(directory)
            directory = parent
        info = os.stat(path.name, dir_fd=directory, follow_symlinks=False)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > LIMIT:
            raise ValueError
        fd = os.open(path.name, flags | os.O_NONBLOCK, dir_fd=directory)
        with os.fdopen(fd, 'rb') as stream:
            actual = os.fstat(fd)
            if not os.path.samestat(info, actual) or not stat.S_ISREG(actual.st_mode):
                raise ValueError
            raw = stream.read(LIMIT + 1)
    finally:
        os.close(directory)
    if len(raw) > LIMIT:
        raise ValueError
    text = raw.decode('utf-8')
    if path.suffix == '.toml':
        import tomllib
        return tomllib.loads(text)
    return json.loads(text, object_pairs_hook=unique, parse_constant=invalid)


def search_state(env):
    if 'ENABLE_TOOL_SEARCH' not in env:
        return 'unset'
    flag = env['ENABLE_TOOL_SEARCH']
    if flag is False or flag == 'false':
        return 'off'
    if flag is True or flag == 'true':
        return 'on'
    return 'unknown'


def check(source, server):
    if source == 'claude-env' or source.endswith('-settings'):
        if server is not None:
            raise ValueError
        if source == 'claude-env':
            return search_state(os.environ)
        config = read_config(*SOURCES[source])
        env = config.get('env', {})
        if not isinstance(env, dict):
            raise ValueError
        return search_state(env)
    if not server or not re.fullmatch(r'[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,95}', server):
        raise ValueError
    config = read_config(*SOURCES[source])
    if source == 'claude-local':
        config = config.get('projects', {}).get(str(Path.cwd()), {})
    codex = source.startswith('codex-')
    servers = config.get('mcp_servers' if codex else 'mcpServers', {})
    if not isinstance(servers, dict):
        raise ValueError
    if server not in servers:
        return 'absent'
    record = servers[server]
    if not isinstance(record, dict):
        raise ValueError
    if codex and 'enabled' in record:
        if not isinstance(record['enabled'], bool):
            raise ValueError
        return 'enabled' if record['enabled'] else 'disabled'
    return 'present'


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, 'unknown\n')


def main():
    parser = Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument('source', choices=[*SOURCES, 'claude-env'])
    parser.add_argument('--server', help='已知公开服务标识，仅用于 MCP 检查')
    args = parser.parse_args()
    try:
        status = check(args.source, args.server)
    except Exception:
        # 解析器异常可能带有原文。失败时不把内容交给调用方。
        status = 'unknown'
    print(status)
    return 1 if status == 'unknown' else 0


if __name__ == '__main__':
    sys.exit(main())
