#!/usr/bin/env python3
"""Install the Kadena Quantum Vault devnet test page on the devnet server.

Run as root on the server, from the packed copy made by make_page_bundle.py:
    python3 vault_page_setup.zip

What it does, in order, and stops at the first problem:
  1. checks: root, nginx, certbot, PyNaCl, the devnet node, the DNS name
  2. copies the page and the gateway to /opt/quantum-vault-page
  3. starts the gateway as a service on 127.0.0.1:4071 (not reachable from outside)
  4. asks you for the page password (typed here, stored only as a hash)
  5. gets an HTTPS certificate for the name
  6. adds ONE nginx site file for the name; other sites are not touched
  7. checks: no password -> refused, right password -> page

Safe to run again: it updates the files and keeps the certificate. It only
asks for a new password if none is set, or with --new-password.

Open to everyone, or behind a password:
    python3 vault_page_setup.zip --public     no password from now on
    python3 vault_page_setup.zip --private    password again
Without either word it keeps the mode it had (password, the first time).

To remove everything: python3 vault_page_setup.zip --remove
"""
import getpass, json, os, shutil, socket, subprocess, sys, time, urllib.error, urllib.request, zipfile, base64

HOST = os.environ.get("VAULT_PAGE_HOST", "quantumvault.kadena.ws")
USER = os.environ.get("VAULT_PAGE_USER", "nexus")
PORT = 4071
APP = "/opt/quantum-vault-page"
SITE_FILE = "/etc/nginx/sites-available/quantum-vault"
SITE_LINK = "/etc/nginx/sites-enabled/quantum-vault"
PASS_FILE = "/etc/nginx/quantum-vault.htpasswd"
UNIT = "/etc/systemd/system/quantum-vault-page.service"
PUBLIC_MARK = "/etc/nginx/quantum-vault.public"     # present = the page is open to everyone
CERT = f"/etc/letsencrypt/live/{HOST}"
FILES = ["site/index.html", "site/app.js", "site/theme.js", "site/mainnet.js", "site/kqv.js", "site/bip39_english.txt", "site/nexus-mark.png",
         "site/technical/index.html", "site/technical/page.js", "site/technical/poster.jpg", "site/technical/open-target.jpg", "site/technical/og.png",
         "site/technical/signature-anatomy.png", "site/technical/kadena-quantum-vault-devnet-demo.mp4",
         "server/vault_gateway.py"]


def say(text):
    print(text, flush=True)


def stop(text):
    say(f"\nSTOPPED: {text}")
    sys.exit(1)


def run(*cmd, check=True, **kw):
    done = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if check and done.returncode != 0:
        stop(f"`{' '.join(cmd)}` failed:\n{(done.stdout + done.stderr).strip()[-800:]}")
    return done


def nginx_site(with_tls, public=False):
    acme = "    location /.well-known/acme-challenge/ { root /var/www/html; }\n"
    if not with_tls:
        return (f"# Kadena Quantum Vault devnet test page (certificate step)\nserver {{\n    listen 80;\n    listen [::]:80;\n"
                f"    server_name {HOST};\n{acme}    location / {{ return 444; }}\n}}\n")
    options = "    include /etc/letsencrypt/options-ssl-nginx.conf;\n" if os.path.exists("/etc/letsencrypt/options-ssl-nginx.conf") else ""
    dhparam = "    ssl_dhparam /etc/letsencrypt/ssl-dhparams.pem;\n" if os.path.exists("/etc/letsencrypt/ssl-dhparams.pem") else ""
    # Public: automated browsers may open the page (many of them obey robots.txt and refuse a
    # page that says Disallow). Search engines are still asked not to list it (X-Robots-Tag).
    robots = "Allow: /" if public else "Disallow: /"
    gate = "" if public else (f'        auth_basic "Kadena Quantum Vault (devnet)";\n'
                              f"        auth_basic_user_file {PASS_FILE};\n")
    return f"""# Kadena Quantum Vault devnet test page. Written by setup_page.py; edit there, not here.
server {{
    listen 80;
    listen [::]:80;
    server_name {HOST};
{acme}    location / {{ return 301 https://$host$request_uri; }}
}}
server {{
    listen 443 ssl;
    listen [::]:443 ssl;
    server_name {HOST};
    ssl_certificate {CERT}/fullchain.pem;
    ssl_certificate_key {CERT}/privkey.pem;
{options}{dhparam}    client_max_body_size 32k;
    add_header X-Robots-Tag "noindex, nofollow" always;
    add_header Strict-Transport-Security "max-age=31536000" always;
    location = /robots.txt {{ default_type text/plain; return 200 "User-agent: *\\n{robots}\\n"; }}
    # The technical note and its video are plain files, served by nginx itself.
    location = /technical {{ return 301 /technical/; }}
    location /technical/ {{
{gate}        root {APP}/site;
        index index.html;
        add_header X-Robots-Tag "noindex, nofollow" always;
        add_header Strict-Transport-Security "max-age=31536000" always;
        add_header X-Content-Type-Options "nosniff" always;
        add_header Referrer-Policy "no-referrer" always;
        add_header Content-Security-Policy "default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; img-src 'self'; media-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'" always;
    }}
    location / {{
{gate}        proxy_pass http://127.0.0.1:{PORT};
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header Authorization "";
        proxy_read_timeout 240s;
    }}
}}
"""


def unit_text(as_root):
    who = "" if as_root else "DynamicUser=yes\n"
    return f"""[Unit]
Description=Kadena Quantum Vault devnet test page gateway
After=network-online.target docker.service

[Service]
ExecStart={sys.executable} {APP}/server/vault_gateway.py
Environment=VAULT_PAGE_PORT={PORT}
Environment=VAULT_PAGE_NODE=http://localhost:8080
Environment=PYTHONUNBUFFERED=1
Restart=on-failure
RestartSec=5
{who}NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome={'read-only' if as_root else 'yes'}
PrivateTmp=yes
ProtectKernelTunables=yes
ProtectControlGroups=yes

[Install]
WantedBy=multi-user.target
"""


def reload_nginx(restore=None):
    test = run("nginx", "-t", check=False)
    if test.returncode != 0:
        if restore is not None:
            restore()
            run("nginx", "-t")
        stop(f"nginx refused the new site file, so it was taken out again and nothing changed:\n{test.stderr.strip()[-600:]}")
    run("systemctl", "reload", "nginx")


def fetch(url, password=None):
    req = urllib.request.Request(url)
    if password is not None:
        req.add_header("Authorization", "Basic " + base64.b64encode(f"{USER}:{password}".encode()).decode())
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.status, resp.read(400)
    except urllib.error.HTTPError as err:
        return err.code, b""
    except (urllib.error.URLError, OSError) as err:
        return 0, str(err).encode()


def remove():
    run("systemctl", "disable", "--now", "quantum-vault-page", check=False)
    for path in (SITE_LINK, SITE_FILE, PASS_FILE, PUBLIC_MARK, UNIT):
        if os.path.lexists(path):
            os.remove(path)
    shutil.rmtree(APP, ignore_errors=True)
    run("systemctl", "daemon-reload")
    reload_nginx()
    say(f"Removed. The certificate for {HOST} is kept; delete it with: certbot delete --cert-name {HOST}")


def main():
    if os.geteuid() != 0:
        stop("run this as root")
    if "--remove" in sys.argv:
        return remove()
    packed = os.path.abspath(sys.argv[0])
    if not zipfile.is_zipfile(packed):
        stop("run the packed copy: python3 vault_page_setup.zip")

    # 1. checks
    for tool in ("nginx", "certbot", "openssl", "systemctl"):
        if not shutil.which(tool):
            stop(f"`{tool}` is not installed on this server")
    if run(sys.executable, "-c", "import nacl.signing", check=False).returncode != 0:
        stop("Python cannot import PyNaCl (pip3 install pynacl)")
    try:
        resolved = sorted({a[4][0] for a in socket.getaddrinfo(HOST, 80, socket.AF_INET)})
    except OSError:
        stop(f"{HOST} does not resolve yet. Check the DNS record, wait a few minutes and run this again.")
    mine = run("hostname", "-I").stdout.split()
    if not set(resolved) & set(mine):
        stop(f"{HOST} points to {resolved}, and this server is {mine}. Fix the DNS record and run this again.")
    say(f"[ok] checks passed; {HOST} points to this server")

    # 2. files
    with zipfile.ZipFile(packed) as z:
        for name in FILES:
            target = os.path.join(APP, name)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, "wb") as f:
                f.write(z.read(name))
            os.chmod(target, 0o644)
    for folder in (APP, APP + "/site", APP + "/site/technical", APP + "/server"):
        os.chmod(folder, 0o755)
    say(f"[ok] page and gateway copied to {APP}")

    # 3. gateway service
    other_user = run("runuser", "-u", "nobody", "--", sys.executable, "-c", "import nacl.signing", check=False).returncode == 0
    with open(UNIT, "w") as f:
        f.write(unit_text(as_root=not other_user))
    run("systemctl", "daemon-reload")
    run("systemctl", "enable", "quantum-vault-page")
    run("systemctl", "restart", "quantum-vault-page")
    for _ in range(20):
        status, _ = fetch(f"http://127.0.0.1:{PORT}/")
        if status == 200:
            break
        time.sleep(0.5)
    else:
        stop("the gateway did not start. See: journalctl -u quantum-vault-page -n 30")
    try:
        ask = urllib.request.Request(f"http://127.0.0.1:{PORT}/api/info", data=b"{}", headers={"Content-Type": "application/json"})
        info = json.loads(urllib.request.urlopen(ask, timeout=30).read())
    except (OSError, ValueError) as err:
        stop(f"the gateway cannot reach the devnet node on localhost:8080: {err}")
    if info.get("blockHeight") is None:
        stop("the gateway started, but the devnet node gave no block height")
    say(f"[ok] the gateway reads the devnet (block {info['blockHeight']}, contract {info['module']})")
    say(f"[ok] gateway running on 127.0.0.1:{PORT}" + ("" if other_user else " (as root: PyNaCl is installed for root only)"))

    # 4. open to everyone, or behind a password
    if "--public" in sys.argv and "--private" in sys.argv:
        stop("choose one of --public and --private")
    if "--public" in sys.argv:
        open(PUBLIC_MARK, "w").close()
    elif "--private" in sys.argv and os.path.exists(PUBLIC_MARK):
        os.remove(PUBLIC_MARK)
    public = os.path.exists(PUBLIC_MARK)
    password = None
    if public:
        say("[ok] mode: open to everyone, no password (change back with --private)")
    elif not os.path.exists(PASS_FILE) or "--new-password" in sys.argv:
        say(f"\nChoose the password for the page (user name: {USER}). At least 12 characters. It is not shown while you type.")
        while True:
            password = getpass.getpass("Password: ")
            if len(password) < 12:
                say("Too short.")
            elif password != getpass.getpass("Again: "):
                say("They do not match.")
            else:
                break
        hashed = run("openssl", "passwd", "-apr1", "-stdin", input=password + "\n").stdout.strip()
        fd = os.open(PASS_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o640)
        with os.fdopen(fd, "w") as f:
            f.write(f"{USER}:{hashed}\n")
        shutil.chown(PASS_FILE, "root", "www-data")
        say("[ok] password stored (as a hash)")
    else:
        say("[ok] keeping the existing password (use --new-password to change it)")

    def take_out():
        for path in (SITE_LINK, SITE_FILE):
            if os.path.lexists(path):
                os.remove(path)

    def put_in(text):
        with open(SITE_FILE, "w") as f:
            f.write(text)
        if not os.path.lexists(SITE_LINK):
            os.symlink(SITE_FILE, SITE_LINK)

    # 5. certificate
    if not os.path.exists(f"{CERT}/fullchain.pem"):
        os.makedirs("/var/www/html", exist_ok=True)
        put_in(nginx_site(with_tls=False))
        reload_nginx(restore=take_out)
        got = run("certbot", "certonly", "--webroot", "-w", "/var/www/html", "-d", HOST, "--non-interactive", "--agree-tos",
                  "--keep-until-expiring", check=False)
        if got.returncode != 0 and "register" in (got.stdout + got.stderr).lower():
            got = run("certbot", "certonly", "--webroot", "-w", "/var/www/html", "-d", HOST, "--non-interactive",
                      "--agree-tos", "--register-unsafely-without-email", check=False)
        if got.returncode != 0:
            take_out()
            reload_nginx()
            stop(f"could not get the certificate (the site file was taken out again):\n{(got.stdout + got.stderr).strip()[-800:]}")
        say(f"[ok] HTTPS certificate issued for {HOST}")
    else:
        say("[ok] HTTPS certificate already there")

    # 6. the real site
    put_in(nginx_site(with_tls=True, public=public))
    reload_nginx(restore=take_out)
    say("[ok] nginx site added; other sites untouched")

    # 7. checks from outside in
    time.sleep(1)
    if public:
        status, body = fetch(f"https://{HOST}/")
        if status != 200 or b"Kadena Quantum Vault" not in body:
            stop(f"expected the page to open without a password, got {status}")
        say("[ok] the page opens without a password")
        status, body = fetch(f"https://{HOST}/technical/")
        if status != 200 or b"technical note" not in body:
            stop(f"expected the technical note at /technical/, got {status}")
        say("[ok] the technical note opens at /technical/")
        say(f"\nDONE. Open https://{HOST}/  (public)")
        return
    status, _ = fetch(f"https://{HOST}/")
    if status != 401:
        stop(f"expected the page to refuse a visitor with no password (401), got {status}")
    say("[ok] without the password: refused")
    status, _ = fetch(f"https://{HOST}/api/info", password="definitely-not-the-password")
    if status != 401:
        stop(f"expected a wrong password to be refused (401), got {status}")
    say("[ok] with a wrong password: refused")
    if password is not None:
        status, body = fetch(f"https://{HOST}/", password=password)
        if status != 200 or b"Kadena Quantum Vault" not in body:
            stop(f"expected the page with the right password, got {status}")
        say("[ok] with the right password: page served")
    say(f"\nDONE. Open https://{HOST}/  (user name: {USER})")


if __name__ == "__main__":
    main()
