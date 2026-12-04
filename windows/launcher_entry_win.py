"""Windows 開始功能表捷徑管理。"""

import os
import subprocess

from core.logger import get_logger

logger = get_logger(__name__)

_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
try {
    $action = $env:OA_ACTION
    if (Test-Path Env:OA_PROGRAMS) { $programs = $env:OA_PROGRAMS }
    else { $programs = [Environment]::GetFolderPath('Programs') }
    $link = Join-Path $programs 'OpenAver.lnk'
    $shell = New-Object -ComObject WScript.Shell
    $state = 'ABSENT'
    if (Test-Path -LiteralPath $link) {
        $target = $shell.CreateShortcut($link).TargetPath
        $leaf = $null
        if (-not [string]::IsNullOrWhiteSpace($target)) {
            try { $leaf = Split-Path -Leaf $target } catch { $leaf = $null }
        }
        if (-not $leaf -or $leaf -ine 'OpenAver.bat') { $state = 'FOREIGN' }
        elseif ([IO.Path]::GetFullPath($target) -ieq [IO.Path]::GetFullPath($env:OA_TARGET)) {
            $state = 'ADDED'
        } else { $state = 'OTHER' }
    }
    if ($action -eq 'state') { Write-Output $state; exit 0 }
    if ($state -eq 'FOREIGN') { Write-Output 'FOREIGN'; exit 0 }
    if ($action -eq 'add') {
        $shortcut = $shell.CreateShortcut($link)
        $shortcut.TargetPath = $env:OA_TARGET
        $shortcut.WorkingDirectory = $env:OA_ROOT
        $shortcut.Description = 'OpenAver'
        $shortcut.IconLocation = "$($env:OA_ICON),0"
        $shortcut.Save()
        Write-Output 'ADDED'; exit 0
    }
    if ($action -eq 'remove') {
        if ($state -ne 'ABSENT') { Remove-Item -LiteralPath $link -Force }
        Write-Output 'ABSENT'; exit 0
    }
    Write-Output 'ERR'; exit 1
} catch { Write-Output 'ERR'; exit 1 }
"""


def _result(action, returncode, output):
    marker = output.decode('ascii', 'replace').strip()
    markers = {'ADDED', 'ABSENT', 'OTHER', 'FOREIGN', 'ERR'}
    if returncode or marker not in markers or marker == 'ERR':
        return {'ok': False, 'reason': 'error' if action == 'state' else 'write_failed'}
    if action == 'state':
        return {'ok': True, 'reason': None, 'added': marker == 'ADDED'}
    if marker == 'FOREIGN':
        return {'ok': False, 'reason': 'foreign', 'added': False}
    if marker != {'add': 'ADDED', 'remove': 'ABSENT'}[action]:
        return {'ok': False, 'reason': 'error'}
    return {'ok': True, 'reason': None, 'added': marker == 'ADDED'}


def _run(action, root, programs_dir):
    env = os.environ.copy()
    env.update({
        'OA_ACTION': action,
        'OA_ROOT': str(root),
        'OA_TARGET': os.path.join(str(root), 'OpenAver.bat'),
        'OA_ICON': os.path.join(str(root), 'app', 'web', 'static', 'openaver.ico'),
    })
    env.pop('OA_PROGRAMS', None)
    if programs_dir is not None:
        env['OA_PROGRAMS'] = str(programs_dir)
    try:
        process = subprocess.run(
            ['powershell.exe', '-NoProfile', '-NonInteractive', '-ExecutionPolicy',
             'Bypass', '-Command', _SCRIPT],
            env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=20,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
    except (OSError, subprocess.TimeoutExpired):
        logger.exception('Windows launcher shell unavailable')
        return {'ok': False, 'reason': 'shell_unavailable'}
    result = _result(action, process.returncode, process.stdout)
    if not result['ok'] and result['reason'] != 'foreign':
        logger.error('Windows launcher action failed: %s', action)
    return result


def state(root, programs_dir=None):
    return _run('state', root, programs_dir)


def add(root, programs_dir=None):
    return _run('add', root, programs_dir)


def remove(root, programs_dir=None):
    return _run('remove', root, programs_dir)
