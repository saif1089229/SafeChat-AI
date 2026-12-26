"""Build the Android app, start it on the emulator of Android Studio and test it.

Start it with run_android_test.bat (double click). The first time it downloads about 3 GB
(Java 21, the Android tools and a virtual phone with Android 16) and asks you to accept the licences of Google.

It uses a separate test database (port 5434) and test accounts. It never touches the real database.
Results: testing/android/record.csv, screenshots and log.txt.
"""

import csv
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import traceback
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path
from xml.etree import ElementTree

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
TMP = HERE / '.tmp'
OUT = HERE / 'android'
TOOLS = HERE / '.tools'  # Java, Android tools and the virtual phone, about 10 GB. Can be deleted after the test.
IMAGES = ('system-images;android-36;google_apis;x86_64', 'system-images;android-36;google_apis_playstore;x86_64')
PHONE = 'safechat_phone'
WEB = ROOT / 'frontend' / 'safechat'
APP = 'ae.ac.adu.safechat'
SERVER = 'http://10.0.2.2:8014'  # the emulator reaches this computer under 10.0.2.2
FIELDS = ['step', 'time', 'area', 'action', 'expected', 'actual', 'result', 'screenshot']
WINDOWS = os.name == 'nt'
sys.path.insert(0, str(ROOT / 'backend' / 'safechat'))


def log(*parts):
    line = f'{datetime.now():%H:%M:%S} ' + ' '.join(str(p) for p in parts)
    print(line, flush=True)
    with open(OUT / 'log.txt', 'a', encoding='utf-8') as f:
        f.write(line + '\n')


def run(command, cwd=None, env=None, timeout=1800, check=True):
    """Run a program, keep its output in log.txt and stop if it fails."""
    log('>', ' '.join(map(str, command)))
    done = subprocess.run(command, cwd=cwd, env=env, timeout=timeout, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          stdin=subprocess.DEVNULL, encoding='utf-8', errors='replace')
    log(done.stdout[-6000:].strip())
    if check and done.returncode:
        raise SystemExit(f'STOPPED: {command[0]} ended with code {done.returncode}. See testing/android/log.txt')
    return done.stdout


# ------------------------------------------------------------ preparation
def web(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'SafeChat-Android-test/1.0'}), timeout=60)


def download(url, target, checksum=None, kind='sha256'):
    log('Downloading', url)
    part = target.with_suffix('.part')
    digest = hashlib.new(kind)
    with web(url) as source, open(part, 'wb') as f:
        size, done, shown = int(source.headers.get('Content-Length') or 0), 0, 0
        while block := source.read(1 << 20):
            f.write(block)
            digest.update(block)
            done += len(block)
            if size and done * 10 // size > shown:
                shown = done * 10 // size
                print(f'  {shown * 10} %', flush=True)
    if checksum and digest.hexdigest() != checksum:
        raise SystemExit(f'STOPPED: the download {url} is damaged. Start this file again.')
    part.replace(target)
    return target


def unpack(archive, target):
    """Unpack a ZIP file that has one main folder, and call this folder target."""
    work = target.with_name(target.name + '_new')
    shutil.rmtree(work, ignore_errors=True)
    with zipfile.ZipFile(archive) as z:
        z.extractall(work)
    target.parent.mkdir(parents=True, exist_ok=True)
    next(work.iterdir()).rename(target)
    archive.unlink()


def java_version(home):
    program = Path(home) / 'bin' / ('java.exe' if WINDOWS else 'java')
    if not program.is_file():
        return 0
    text = subprocess.run([program, '-version'], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding='utf-8',
                          errors='replace').stdout
    found = re.search(r'version "(\d+)', text)
    return int(found.group(1)) if found else 0


def find_java():
    """The Android build needs Java 21. Use one that is already here, or download it into testing/.tools."""
    programs = Path(os.getenv('ProgramFiles', r'C:\Program Files'))
    homes = [TOOLS / 'jdk', programs / 'Android' / 'Android Studio' / 'jbr']
    for folder in (programs / 'Java', programs / 'Eclipse Adoptium', programs / 'Microsoft', Path.home() / '.jdks'):
        homes += sorted(folder.glob('*')) if folder.is_dir() else []
    for home in homes:
        if 21 <= java_version(home) <= 24:
            return home
    # Two official sources of the free OpenJDK 21. The second one is used if the first one does not answer.
    try:
        package = json.load(web('https://api.adoptium.net/v3/assets/latest/21/hotspot'
                                '?architecture=x64&image_type=jdk&os=windows&vendor=eclipse'))[0]['binary']['package']
        archive = download(package['link'], TOOLS / 'jdk.zip', package['checksum'])
    except (OSError, ValueError, LookupError) as error:
        log('Eclipse Adoptium did not answer:', error, '- trying Microsoft')
        address = 'https://aka.ms/download-jdk/microsoft-jdk-21-windows-x64.zip'
        checksum = web(address + '.sha256sum.txt').read().decode('ascii', 'ignore').split()[0].lower()
        archive = download(address, TOOLS / 'jdk.zip', checksum)
    unpack(archive, TOOLS / 'jdk')
    return TOOLS / 'jdk'


def command_tools_address(text):
    """Address and SHA-1 of the Windows command line tools in the package list of Google."""
    base = 'https://dl.google.com/android/repository/'
    packages = {package.get('path'): package for package in ElementTree.fromstring(text).iter('remotePackage')}
    for version in ('20.0', '19.0', 'latest'):  # newer versions may drop sdkmanager, Google calls it deprecated
        if f'cmdline-tools;{version}' in packages:
            for archive in packages[f'cmdline-tools;{version}'].iter('archive'):
                if archive.findtext('host-os') == 'windows':
                    return base + archive.findtext('complete/url'), archive.findtext('complete/checksum')
    raise SystemExit('STOPPED: the Android command line tools were not found in the list of Google.')


def find_tools():
    """Everything for Android goes into testing/.tools. The Android Studio on this computer is not changed."""
    TOOLS.mkdir(exist_ok=True)
    sdk, avd = TOOLS / 'sdk', TOOLS / 'avd'
    avd.mkdir(exist_ok=True)
    free = shutil.disk_usage(TOOLS).free / 1e9
    log(f'Free space: {free:.0f} GB here, {shutil.disk_usage(Path.home()).free / 1e9:.0f} GB on the drive of the user folder')
    if free < 15 and not (sdk / 'system-images').is_dir():
        raise SystemExit('STOPPED: about 15 GB of free space are needed on this drive.')
    java = find_java()
    env = dict(os.environ, ANDROID_HOME=str(sdk), ANDROID_SDK_ROOT=str(sdk), ANDROID_AVD_HOME=str(avd), JAVA_HOME=str(java))
    log('Java', java_version(java), 'in', java)
    command_tools = sdk / 'cmdline-tools' / 'latest'
    if not command_tools.is_dir():
        url, checksum = command_tools_address(web('https://dl.google.com/android/repository/repository2-3.xml').read())
        unpack(download(url, TOOLS / 'tools.zip', checksum, 'sha1'), command_tools)

    def install(*packages):
        missing = [p for p in packages if not (sdk / Path(*p.split(';')) / 'package.xml').is_file()]
        if not missing:
            return True
        log('Installing', missing)
        print('\n*** If a licence text of Google is shown: read it, then type y and press Enter to accept it. ***\n', flush=True)
        code = subprocess.run([str(command_tools / 'bin' / 'sdkmanager.bat'), f'--sdk_root={sdk}', '--install', *missing], env=env).returncode
        missing = [p for p in packages if not (sdk / Path(*p.split(';')) / 'package.xml').is_file()]
        log('Installed' if not missing else f'Not installed: {missing} (code {code})')
        return not missing

    if not install('platform-tools', 'emulator', 'platforms;android-36', 'build-tools;35.0.0'):
        raise SystemExit('STOPPED: the Android tools are not complete. Were the licences accepted with y?')
    emulator = sdk / 'emulator' / 'emulator.exe'
    check = subprocess.run([str(emulator), '-accel-check'], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           encoding='utf-8', errors='replace')
    log('Virtual machine support:', check.stdout.strip())
    if check.returncode:
        raise SystemExit('STOPPED: Windows cannot start a fast virtual phone yet. Open "Turn Windows features on or off", '
                         'tick "Windows Hypervisor Platform", press OK, restart the computer and start this file again.')
    image = next((name for name in IMAGES if install(name)), None)
    if not image:
        raise SystemExit('STOPPED: the virtual phone could not be downloaded. Were the licences accepted with y?')
    if not (avd / f'{PHONE}.ini').is_file():
        run([str(command_tools / 'bin' / 'avdmanager.bat'), 'create', 'avd', '-n', PHONE, '-k', image, '-d', 'pixel_7'], env=env)
    return sdk, env


def start_database():
    tools = ROOT / 'postgres' / 'pgsql' / 'bin'
    data = TMP / 'pgdata'
    if not (data / 'PG_VERSION').is_file():
        run([tools / 'initdb.exe', '-D', data, '-U', 'postgres', '-A', 'trust', '-E', 'UTF8', '--locale=C'])
    # Not run(): the server keeps the output open, and the script would wait for ever.
    subprocess.run([tools / 'pg_ctl.exe', '-D', data, '-o', '-p 5434', '-l', TMP / 'pg.log', '-w', 'start'],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, timeout=90)
    log('Test database started on port 5434')
    return lambda: subprocess.run([tools / 'pg_ctl.exe', '-D', data, '-m', 'fast', 'stop'],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=90)


def start_backend():
    try:
        urllib.request.urlopen('http://127.0.0.1:8014/health', timeout=3)
        raise SystemExit('STOPPED: another SafeChat backend runs on port 8014. Close its window and start again.')
    except OSError:
        pass
    out = open(OUT / 'backend.txt', 'w', encoding='utf-8')
    process = subprocess.Popen([sys.executable, str(HERE / 'start_test_app.py'), '--android'], stdout=out, stderr=out,
                               stdin=subprocess.DEVNULL)
    for _ in range(90):
        time.sleep(1)
        if process.poll() is not None:
            break
        try:
            urllib.request.urlopen('http://127.0.0.1:8014/health', timeout=3)
            log('Test backend started on port 8014')
            return process
        except OSError:
            continue
    process.kill()
    raise SystemExit('STOPPED: the backend did not start. See testing/android/backend.txt')


def build(env):
    npm, npx = (shutil.which(n + '.cmd') or n for n in ('npm', 'npx'))
    run([npm, 'install', '--no-audit', '--no-fund'], WEB)
    run([npm, 'run', 'build'], WEB)
    run([npx, 'cap', 'sync', 'android'], WEB)
    run([str(WEB / 'android' / 'gradlew.bat'), 'assembleDebug', '--console=plain'], WEB / 'android', env, 3600)
    apk = WEB / 'android' / 'app' / 'build' / 'outputs' / 'apk' / 'debug' / 'app-debug.apk'
    log('APK', apk, round(apk.stat().st_size / 1e6, 1), 'MB')
    return apk


class Phone:
    """The emulator, used with adb: real taps, real keyboard input and real screenshots."""

    def __init__(self, sdk, env):
        self.adb_path = sdk / 'platform-tools' / ('adb.exe' if WINDOWS else 'adb')
        self.emulator = sdk / 'emulator' / ('emulator.exe' if WINDOWS else 'emulator')
        self.env, self.serial, self.started = env, None, None
        self.offset = (0, 0)

    def adb(self, *args, raw=False, timeout=120):
        command = [str(self.adb_path)] + (['-s', self.serial] if self.serial else []) + [str(a) for a in args]
        done = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, timeout=timeout)
        return done.stdout if raw else done.stdout.decode('utf-8', 'replace').strip()

    def shell(self, command, timeout=120):
        return self.adb('shell', command, timeout=timeout)

    def emulators(self):
        return re.findall(r'^(emulator-\d+)\s+device', self.adb('devices'), re.M)

    def start(self):
        running = self.emulators()
        if not running:
            log('Starting the virtual phone', PHONE)
            out = open(OUT / 'emulator.txt', 'w', encoding='utf-8')
            self.started = subprocess.Popen([str(self.emulator), '-avd', PHONE, '-no-snapshot', '-no-boot-anim'],
                                            env=self.env, stdout=out, stderr=out, stdin=subprocess.DEVNULL)
            for _ in range(150):
                time.sleep(2)
                running = self.emulators()
                if running or self.started.poll() is not None:
                    break
        if not running:
            raise SystemExit('STOPPED: the virtual phone did not start. See testing/android/emulator.txt')
        self.serial = running[0]
        for _ in range(450):
            if self.shell('getprop sys.boot_completed') == '1':
                break
            time.sleep(2)
        time.sleep(8)
        self.shell('input keyevent KEYCODE_WAKEUP')
        self.shell('wm dismiss-keyguard')
        self.shell('settings put global window_animation_scale 0; settings put global transition_animation_scale 0; '
                   'settings put global animator_duration_scale 0; settings put secure show_ime_with_hard_keyboard 1')
        log('Phone ready:', self.describe())

    def describe(self):
        prop = lambda name: self.shell(f'getprop {name}')
        webview = re.search(r'versionName=(\S+)', self.shell('dumpsys package com.google.android.webview')
                            + self.shell('dumpsys package com.android.webview'))
        return (f'{prop("ro.product.manufacturer")} {prop("ro.product.model")} (emulator), Android '
                f'{prop("ro.build.version.release")}, API {prop("ro.build.version.sdk")}, '
                f'{self.shell("wm size").split(":")[-1].strip()}, WebView {webview.group(1) if webview else "?"}')

    # ---- screen
    def screenshot(self, path):
        path.write_bytes(self.adb('exec-out', 'screencap', '-p', raw=True))

    def layout(self):
        for _ in range(4):
            self.shell('rm -f /sdcard/ui.xml; uiautomator dump /sdcard/ui.xml')
            text = self.shell('cat /sdcard/ui.xml')
            if '<hierarchy' in text:
                return text[text.index('<hierarchy'):]
            time.sleep(1)
        return ''

    def nodes(self):
        text = self.layout()
        found = []
        for node in ElementTree.fromstring(text).iter('node') if text else []:
            box = list(map(int, re.findall(r'-?\d+', node.get('bounds', '[0,0][0,0]'))))
            found.append((node.attrib, box))
        return found

    def measure(self):
        for attributes, box in self.nodes():
            if attributes.get('class') == 'android.webkit.WebView':
                self.offset = (box[0], box[1])
                return box
        return None

    def tap(self, x, y):
        self.shell(f'input tap {round(x)} {round(y)}')

    def type(self, text):
        """ASCII only, through the key input of Android."""
        for part in re.findall(r'.{1,60}', text):
            self.shell("input text '" + part.replace('%', '\\%').replace(' ', '%s') + "'")

    def key(self, name):
        self.shell(f'input keyevent {name}')

    def keyboard_open(self):
        return 'mInputShown=true' in self.shell('dumpsys input_method | grep mInputShown')

    def front(self):
        return self.shell('dumpsys activity activities | grep -E "ResumedActivity" | head -1')

    # ---- app
    def open_app(self):
        text = self.shell(f'am start -W -n {APP}/.MainActivity')
        found = re.search(r'TotalTime: (\d+)', text)
        return int(found.group(1)) if found else None

    def page_port(self):
        for _ in range(30):
            pid = self.shell(f'pidof {APP}').split()
            if pid:
                self.adb('forward', 'tcp:9333', f'localabstract:webview_devtools_remote_{pid[0]}')
                try:
                    pages = json.load(urllib.request.urlopen('http://127.0.0.1:9333/json/list', timeout=5))
                    for page in pages:
                        if page.get('type') == 'page' and page.get('webSocketDebuggerUrl'):
                            return page['webSocketDebuggerUrl']
                except (OSError, ValueError):
                    pass
            time.sleep(1)
        raise RuntimeError('The page inside the app cannot be reached')

    def network(self, on):
        word = 'enable' if on else 'disable'
        self.shell(f'svc wifi {word}; svc data {word}; cmd connectivity airplane-mode {"disable" if on else "enable"}')

    def rotate(self, landscape):
        self.shell(f'settings put system accelerometer_rotation 0; settings put system user_rotation {1 if landscape else 0}')

    def stop(self):
        if self.started:
            self.adb('emu', 'kill')
            time.sleep(5)
            self.serial = None
            self.adb('kill-server')


HELPERS = r"""
window.__see = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(e).visibility !== 'hidden' };
window.__get = (css, text) => { const all = [...document.querySelectorAll(css)].filter((e) => __see(e)
    && (!text || (e.innerText || e.value || '').includes(text)));
    all.sort((a, b) => (a.innerText || '').length - (b.innerText || '').length); return all[0] };
window.__label = (text) => { const l = [...document.querySelectorAll('label')].find((e) => __see(e) && e.innerText.trim().startsWith(text));
    return l && l.querySelector('input, textarea') };
true
"""


class Page:
    """Reads the page inside the app. Taps and typing go through the phone."""

    def __init__(self, phone):
        self.phone = phone
        self.connect()

    def connect(self):
        from websockets.sync.client import connect
        self.socket = connect(self.phone.page_port(), max_size=None, open_timeout=15)
        self.number = 0
        self.wait('document.querySelector("#root") && document.querySelector("#root").innerText.length > 0', 'the app is drawn')
        self.phone.measure()

    def send(self, method, **params):
        self.number += 1
        self.socket.send(json.dumps({'id': self.number, 'method': method, 'params': params}))
        while True:
            answer = json.loads(self.socket.recv(timeout=30))
            if answer.get('id') == self.number:
                if 'error' in answer:
                    raise RuntimeError(answer['error'].get('message'))
                return answer['result']

    def js(self, code):
        result = self.send('Runtime.evaluate', expression=f'{HELPERS};\n{code}', returnByValue=True, awaitPromise=True)
        if 'exceptionDetails' in result:
            raise RuntimeError(result['exceptionDetails'].get('exception', {}).get('description', 'script error')[:300])
        return result['result'].get('value')

    def wait(self, code, what, seconds=20):
        end = time.time() + seconds
        while time.time() < end:
            try:
                value = self.js(code)
                if value:
                    return value
            except RuntimeError:
                pass
            time.sleep(0.4)
        raise AssertionError(f'Not seen within {seconds} s: {what}')

    def tap(self, find, what='element'):
        """find is a piece of script that returns the element, for example __get('button', 'Send')."""
        self.wait(f'!!({find})', what)
        self.js(f"({find}).scrollIntoView({{block: 'center'}}); true")
        time.sleep(0.3)
        x, y, ratio = self.js(f'(() => {{ const r = ({find}).getBoundingClientRect(); '
                              'return [r.x + r.width / 2, r.y + r.height / 2, devicePixelRatio] })()')
        self.phone.tap(self.phone.offset[0] + x * ratio, self.phone.offset[1] + y * ratio)
        time.sleep(0.5)

    def fill(self, find, text, what='field'):
        self.tap(find, what)
        if self.js(f'({find}).value'):
            self.js(f'({find}).select(); true')
            self.phone.key('KEYCODE_DEL')
        self.phone.type(text)
        self.wait(f'({find}).value === {json.dumps(text)}', f'the typed text in {what}', 8)

    def press(self, text, css='button'):
        self.tap(f'__get({json.dumps(css)}, {json.dumps(text)})', f'button "{text}"')

    def alert(self, part, seconds=20):
        return self.wait(f"(() => {{ const e = [...document.querySelectorAll('[role=alert],[role=status]')].find(e => __see(e) "
                         f"&& e.innerText.includes({json.dumps(part)})); return e && e.innerText.replace(/\\s+/g, ' ').trim() }})()",
                         f'message with "{part}"', seconds)

    def hide_keyboard(self):
        if self.phone.keyboard_open():
            self.phone.key('KEYCODE_BACK')
            time.sleep(1)

    def message(self, part):
        return f"__get('article.message .text', {json.dumps(part)})"

    def send_text(self, text):
        self.fill("document.querySelector('.message-input')", text, 'the message field')
        self.tap("document.querySelector('.send-button')", 'Send')


class Record:
    def __init__(self, phone):
        self.phone, self.rows = phone, []

    def step(self, area, action, expected, test, shot=None):
        number = len(self.rows) + 1
        started = datetime.now()
        try:
            actual, result = test() or 'As expected', 'Pass'
        except Exception as error:
            log(traceback.format_exc())
            actual, result = f'{type(error).__name__}: {error}'[:400], 'Fail'
            shot = shot or 'failed'
        file = ''
        if shot:
            file = f'android_{number:02d}_{shot}.png'
            time.sleep(0.6)
            self.phone.screenshot(OUT / file)
        self.rows.append(dict(zip(FIELDS, [number, f'{started:%Y-%m-%d %H:%M:%S}', area, action, expected, actual, result, file])))
        log(f'{number:02d} {result}: {action} -> {actual}')
        with open(OUT / 'record.csv', 'w', newline='', encoding='utf-8-sig') as f:
            writer = csv.DictWriter(f, FIELDS)
            writer.writeheader()
            writer.writerows(self.rows)


# ------------------------------------------------------------ the test
def test_app(phone, install, server=SERVER):
    from security import _totp_at
    accounts = json.loads((TMP / 'accounts.json').read_text())
    email = '9000010@students.adu.ac.ae'
    password = accounts[email]
    record = Record(phone)
    step = record.step
    state = {}

    def start():
        text = install()
        used = phone.open_app()
        state['page'] = Page(phone)
        state['page'].wait("!!__get('h1', 'SafeChat AI')", 'the sign-in screen')
        return f'{text}. The sign-in screen is open, start time {used} ms'
    step('Installation', 'Install the APK and open the app', 'The sign-in screen is shown', start, 'open')
    if 'page' not in state:
        raise SystemExit('STOPPED: the app did not open.')
    page = state['page']

    def bars():
        top = page.js("getComputedStyle(document.documentElement).getPropertyValue('--safe-area-inset-top') + ' / ' + "
                      "Math.round(document.querySelector('h1').getBoundingClientRect().top) + ' px'")
        wide = page.js('document.documentElement.scrollWidth - innerWidth')
        assert wide <= 0, f'The page is {wide} px too wide'
        return f'Nothing is cut off (safe area / title position: {top})'
    step('Interface', 'Look at the sign-in screen', 'It fits the screen', bars)

    def sign_in(secret, code=None):
        page.fill("__label('University email')", email, 'email')
        page.fill("__label('Password')", secret, 'password')
        if code:
            page.fill("__label('Authenticator code')", code, 'code')
        page.hide_keyboard()
        page.tap("document.querySelector('form button[type=submit]')", 'Sign in')

    def no_address():
        sign_in(password)
        return page.alert('Cannot reach')
    step('Error handling', 'Sign in before the server address is set', 'A clear message', no_address, 'no_server')

    def address():
        page.press('Server settings')
        page.fill("__label('Backend API URL')", server, 'server address')
        page.hide_keyboard()
        page.press('Save URL')
        return page.alert('Server set to')
    step('Navigation', 'Set the server address in "Server settings"', 'Saved with a message', address, 'server')

    def wrong():
        sign_in('Wrong!Password1')
        return page.alert('incorrect')
    step('Authentication', 'Sign in with a wrong password', 'Refused with a message', wrong)

    def signed_in():
        page.wait("!!__get('button', 'Sign out')", 'the chat screen')
        page.wait("!!__get('.channel')", 'the chat list (needs the session cookie)')

    def right():
        sign_in(password)
        signed_in()
        time.sleep(6)
        assert page.js("!__get('[role=alert]')"), page.js("__get('[role=alert]').innerText")
        return 'The chat list is loaded, the session cookie works'
    step('Authentication', 'Sign in with the correct password', 'The chat list is loaded', right, 'chat_list')

    def hidden():
        text = page.js('document.cookie + JSON.stringify(localStorage)')
        assert 'safechat_session' not in text, 'The session can be read by scripts'
        return 'Scripts in the page cannot read the session cookie'
    step('Security', 'Look for the session cookie from inside the page', 'Not readable', hidden)

    def profile():
        page.press('Profile & Friends', '.mobile-nav button')
        page.wait("!!__get('h2', 'My profile')", 'the profile')
        course = "[...document.querySelectorAll('.friend')].find(e => e.innerText.includes('CSC305')).querySelector('button')"
        page.tap(course, 'Join chat')
        page.wait(f"({course}).innerText === 'Leave'", 'the button "Leave"')
        return 'Profile, security, courses, friends and people are reachable; CSC305 is joined'
    step('Navigation', 'Open the profile and join a course', 'The course is joined', profile, 'profile')

    def english():
        page.press('Chats', '.mobile-nav button')
        page.tap("__get('.channel', 'CSC305')", 'CSC305')
        page.send_text('Hello from the Android app')
        page.wait(f"!!{page.message('Hello from the Android app')}", 'the message')
        return 'The message is in the chat'
    step('Core function', 'Open the course chat and send an English message', 'The message is shown', english)

    def keyboard():
        field = "document.querySelector('.message-input')"
        page.tap(field, 'the message field')
        time.sleep(2)
        assert phone.keyboard_open(), 'The keyboard did not open'
        bottom, height = page.js(f'[({field}).getBoundingClientRect().bottom, visualViewport.height]')
        assert bottom <= height + 1, f'The field ends at {bottom:.0f} px, only {height:.0f} px are visible'
        return f'The field stays above the keyboard ({bottom:.0f} of {height:.0f} px)'
    step('Interface', 'Open the keyboard', 'It does not cover the message field', keyboard, 'keyboard')

    def arabic():
        text = 'مرحبا، متى موعد المحاضرة؟'
        page.send('Input.insertText', text=text)
        page.tap("document.querySelector('.send-button')", 'Send')
        page.wait(f"!!{page.message('متى موعد المحاضرة')}", 'the Arabic message')
        page.hide_keyboard()
        side = page.js(f"getComputedStyle({page.message('متى موعد المحاضرة')}).direction")
        assert side == 'rtl', side
        return 'Arabic is shown from right to left'
    step('Core function', 'Send an Arabic message', 'Shown from right to left', arabic, 'languages')

    def secret():
        page.send_text('My portal password is Falcon#2026')
        text = page.alert('password sharing')
        page.hide_keyboard()
        phone.screenshot(OUT / 'android_password_warning.png')
        page.press('Safe Rewrite')
        page.wait("document.querySelector('.message-input').value.includes('[REDACTED]')", 'the safe text')
        page.hide_keyboard()
        page.tap("document.querySelector('.send-button')", 'Send')
        page.wait(f"!!{page.message('[REDACTED]')}", 'the safe message')
        page.hide_keyboard()
        return f'{text}. The sent text has no password'
    step('Safety', 'Send a made-up password and use Safe Rewrite', 'Warning, the password is removed', secret, 'password_removed')

    def picture():
        phone.adb('push', HERE / 'android_picture.png', '/sdcard/Pictures/safechat_test.png')
        phone.shell('am broadcast -a android.intent.action.MEDIA_SCANNER_SCAN_FILE -d file:///sdcard/Pictures/safechat_test.png; '
                    'content call --uri content://media --method scan_volume --arg external_primary')
        time.sleep(3)
        page.tap("document.querySelector('.image-button')", 'Image')
        for _ in range(12):
            time.sleep(2)
            if page.js("!!document.querySelector('.image-preview')"):
                break
            nodes = phone.nodes()
            choice = None
            for wanted in (r'^(Add|Done|Select|Open)\b', r'safechat_test', r'Photo taken|thumbnail', r'^(Photos|Files|Media picker|Photos & videos)$'):
                for data, box in nodes:
                    words = f'{data.get("text", "")}|{data.get("content-desc", "")}|{data.get("resource-id", "")}'
                    if any(re.search(wanted, part) for part in words.split('|') if part) and box[2] > box[0] and data.get('enabled') == 'true' \
                            and data.get('package') != APP:
                        choice = box
                        break
                if choice:
                    break
            if choice:
                phone.tap((choice[0] + choice[2]) / 2, (choice[1] + choice[3]) / 2)
            else:
                log('Picker not understood:', [(d.get('text'), d.get('content-desc'), d.get('resource-id')) for d, _ in nodes][:40])
                phone.screenshot(OUT / 'android_picker.png')
        page.wait("!!document.querySelector('.image-preview')", 'the preview of the image', 5)
        page.press('Send image')
        text = page.alert('could not be checked')
        page.press('Send anyway')
        page.wait("(() => { const i = [...document.querySelectorAll('img.message-image')].at(-1); return i && i.naturalWidth > 0 })()",
                  'the sent image')
        page.js("[...document.querySelectorAll('img.message-image')].at(-1).scrollIntoView({block: 'center'}); true")
        return f'{text} After "Send anyway" the image is shown'
    step('Core function', 'Choose a picture on the phone and send it', 'The picture is shown in the chat', picture, 'image')

    def back():
        if APP not in phone.front():
            phone.open_app()
        page.hide_keyboard()
        phone.key('KEYCODE_BACK')
        page.wait("!!__get('.channel', 'CSC305') && !__get('.message-input')", 'the chat list after the back button')
        phone.key('KEYCODE_BACK')
        time.sleep(2)
        assert APP not in phone.front(), 'The app is still in front'
        phone.open_app()
        time.sleep(2)
        page.wait("!!__get('.channel', 'CSC305')", 'the chat list')
        return 'Chat, then chat list, then the home screen of the phone; the app opens again where it was'
    step('Navigation', 'Press the back button of the phone twice', 'First the chat list, then the home screen', back)

    def two_factor():
        page.press('Profile & Friends', '.mobile-nav button')
        page.press('Set up 2FA')
        key = page.wait("__get('.secret-code') && __get('.secret-code').innerText.trim()", 'the key')
        state['key'] = key
        state['used'] = _totp_at(key, int(time.time()) // 30)
        page.fill("__label('Enter 6-digit code')", state['used'], 'code')
        page.hide_keyboard()
        page.press('Enable 2FA')
        text = page.alert('Two-factor authentication enabled')
        page.js('scrollTo(0, 0); true')
        page.press('Sign out')
        page.wait("!!__label('University email')", 'the sign-in screen')
        sign_in(password)
        page.alert('code required')
        while _totp_at(key, int(time.time()) // 30) == state['used']:
            time.sleep(1)
        state['used'] = _totp_at(key, int(time.time()) // 30)
        page.fill("__label('Authenticator code')", state['used'], 'code')
        page.hide_keyboard()
        phone.screenshot(OUT / 'android_2fa_code.png')
        page.tap("document.querySelector('form button[type=submit]')", 'Sign in')
        signed_in()
        return text + ' The next sign-in needs the code and works'
    step('Security', 'Turn on 2FA and sign in with a code', 'The code is needed and accepted', two_factor)

    def reopen():
        phone.key('KEYCODE_HOME')
        time.sleep(4)
        phone.shell(f'am force-stop {APP}')
        time.sleep(2)
        used = phone.open_app()
        page.connect()
        signed_in()
        return f'Still signed in after closing the app, start time {used} ms'
    step('Authentication', 'Close the app and open it again', 'Still signed in', reopen, 'reopened')

    def offline():
        page.tap("__get('.channel', 'CSC305')", 'CSC305')
        page.wait("!!__get('article.message')", 'the messages')
        phone.network(False)
        text = page.alert('No connection', 40)
        page.send_text('Written without a network')
        page.alert('Your text has been kept', 40)
        page.hide_keyboard()
        phone.screenshot(OUT / 'android_offline.png')
        phone.network(True)
        page.wait("![...document.querySelectorAll('[role=alert]')].some(e => e.innerText.includes('No connection'))", 'the connection', 60)
        time.sleep(3)
        page.tap("document.querySelector('.send-button')", 'Send')
        page.wait(f"!!{page.message('Written without a network')}", 'the message', 30)
        page.hide_keyboard()
        return f'{text} The text is kept and can be sent when the network is back'
    try:
        step('Error handling', 'Turn the network off, write a message, turn it on again', 'Message shown, no text lost', offline)
    finally:
        phone.network(True)

    def landscape():
        phone.rotate(True)
        time.sleep(3)
        phone.measure()
        wide = page.js('document.documentElement.scrollWidth - innerWidth')
        phone.screenshot(OUT / 'android_landscape.png')
        phone.rotate(False)
        time.sleep(3)
        phone.measure()
        assert wide <= 0, f'The page is {wide} px too wide'
        page.wait("!!__get('article.message')", 'the messages')
        return 'The chat fits in landscape and stays open after turning back'
    step('Interface', 'Turn the phone to landscape and back', 'The layout fits', landscape)

    def large():
        phone.shell('settings put system font_scale 1.3')
        time.sleep(4)
        page.connect()
        page.wait("!!__get('button', 'Sign out')", 'the app')
        wide = page.js('document.documentElement.scrollWidth - innerWidth')
        phone.screenshot(OUT / 'android_large_text.png')
        phone.shell('settings put system font_scale 1.0')
        time.sleep(4)
        page.connect()
        page.wait("!!__get('button', 'Sign out')", 'the app')
        assert wide <= 0, f'The page is {wide} px too wide'
        return 'The app stays usable with 130 % text size'
    step('Interface', 'Use a larger text size of the phone', 'The layout fits', large)

    def out():
        page.press('Sign out')
        page.wait("!!__label('University email')", 'the sign-in screen')
        phone.key('KEYCODE_HOME')
        phone.shell(f'am force-stop {APP}')
        phone.open_app()
        page.connect()
        page.wait("!!__label('University email')", 'the sign-in screen after opening again')
        return 'Signed out, also after opening the app again'
    step('Security', 'Sign out, close and open the app', 'The sign-in screen is shown', out)

    def crashes():
        text = phone.shell(f'logcat -d -b crash | grep -A 12 "{APP}" | head -40')
        frozen = phone.shell(f'logcat -d | grep -E "ANR in {APP}" | head -3')
        assert not text and not frozen, (text + frozen)[:300]
        return 'No crash and no freeze in the Android log'
    step('Error handling', 'Read the crash log of Android', 'Empty', crashes)

    (OUT / 'device.txt').write_text(phone.describe(), encoding='utf-8')
    passed = sum(row['result'] == 'Pass' for row in record.rows)
    log(f'FINISHED: {passed} of {len(record.rows)} steps passed on {phone.describe()}')


def main():
    sys.stdout.reconfigure(errors='replace')
    if OUT.is_dir() and any(OUT.iterdir()):  # keep the results of an earlier run
        OUT.rename(HERE / f'android_before_{datetime.now():%d%m_%H%M}')
    OUT.mkdir(parents=True, exist_ok=True)
    TMP.mkdir(exist_ok=True)
    stop_database, backend, phone = None, None, None
    try:
        sdk, env = find_tools()
        phone = Phone(sdk, env)
        apk = build(env)
        stop_database = start_database()
        backend = start_backend()
        phone.start()

        def install():
            phone.shell(f'pm uninstall {APP}')
            phone.shell('logcat -c; logcat -b crash -c')
            text = phone.adb('install', '-r', apk, timeout=300)
            assert 'Success' in text, text
            return f'Installed ({apk.stat().st_size / 1e6:.1f} MB)'
        test_app(phone, install)
    except SystemExit as stop:
        log(stop)
    except Exception:
        log('STOPPED by an error:\n' + traceback.format_exc())
    finally:
        if backend:
            backend.kill()
        if stop_database:
            stop_database()
        if phone:
            phone.stop()
        log('End. Results are in testing/android')


if __name__ == '__main__':
    main()
