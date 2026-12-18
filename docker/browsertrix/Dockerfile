# Browsertrix Crawler for the social-capture workflow, as ONE portable file. It archives pages that need a login into .wacz files using a login profile you create once.
#
#   build   docker build -t prt-browsertrix -f docker/browsertrix/Dockerfile docker/browsertrix            # profile page reachable from this machine only (default)
#           docker build -t prt-browsertrix --build-arg LOCAL_ONLY=false -f docker/browsertrix/Dockerfile docker/browsertrix   # ...or from the local network
#   install docker run --rm prt-browsertrix launcher > ~/bin/prt-browsertrix && chmod +x ~/bin/prt-browsertrix     # the host-side launcher (needs nothing but Docker)
#   use     prt-browsertrix profile facebook https://www.facebook.com/        # sign in ONCE in the browser it opens (address printed), then press Enter in the terminal
#           prt-browsertrix crawl facebook https://www.facebook.com/SomePage  # unattended: writes $BT_HOME/crawls/collections/<name>/<name>.wacz (exit 0 only if written)
#           prt-browsertrix status                                            # saved logins and crawls on disk
#   LOCAL_ONLY decides who may open the profile browser while you sign in: true = this machine only (127.0.0.1); false = anyone on the local network (the launcher prints
#   the address to open from another computer; BT_BIND picks one interface). The crawler puts NO password on that page: while it is open, whoever reaches it controls the
#   signed-in browser, so it closes by itself after BT_PROFILE_MINUTES (default 20) and false belongs on a network you trust. Per run: LOCAL_ONLY=false prt-browsertrix profile ...
#   Limits (seconds): BT_BEHAVIOR_TIMEOUT (scrolling, default 900) and BT_TIMEOUT (how long ONE PAGE may take to load: the crawler's --timeout, default 1500 here; the toolkit
#   passes 60). Other crawler options may follow the command, but not these two: the toolkit adds --waitUntil load (signed-in sites never go quiet), --postLoadDelay and
#   --timeLimit (the whole capture).
#   Everything lives in $BT_HOME (default ~/browsertrix): profiles/ (saved logins: treat them like passwords) and crawls/.
#   (Written without heredocs so it builds with the classic Docker builder as well as BuildKit: the two scripts are written by printf below.)
FROM webrecorder/browsertrix-crawler:latest
ARG LOCAL_ONLY=true
ENV LOCAL_ONLY=${LOCAL_ONLY}
USER root
# the container's entry point
RUN printf '%s\n' \
    '#!/bin/bash' \
    'set -euo pipefail' \
    'cmd="${1:-help}"; shift || true' \
    'case "$cmd" in' \
    '  launcher) cat /usr/local/share/prt-browsertrix-launcher ;;' \
    '  profile)  # profile <name> <url>: opens the browser you sign in with (port 9223; 6080 is the same view over VNC), saves /data/profiles/<name>.tar.gz' \
    '    exec create-login-profile --url "$2" --filename "/data/profiles/${1}.tar.gz" ;;' \
    '  crawl)    # crawl <profile> <url> [name] [crawler options]: one page, scrolled, with its text, as a .wacz; exit status 0 only when a .wacz was written' \
    '    prof="$1"; url="$2"; out="${3:-$(date -u +%Y%m%dT%H%M%SZ)-$(echo "$url" | sed "s#https\?://##; s#[^A-Za-z0-9]#-#g" | cut -c1-50)}"' \
    '    [ -f "/data/profiles/${prof}.tar.gz" ] || { echo "no saved login ${prof}: run: profile ${prof} <login url>" >&2; exit 3; }' \
    '    crawl --url "$url" --profile "/data/profiles/${prof}.tar.gz" --scopeType page --behaviors autoscroll,autoplay,siteSpecific \' \
    '          --behaviorTimeout "${BT_BEHAVIOR_TIMEOUT:-900}" --timeout "${BT_TIMEOUT:-1500}" --generateWACZ --text to-pages \' \
    '          --collection "$out" --cwd /data --workers 1 "${@:4}"' \
    '    ls /data/collections/"$out"/*.wacz ;;' \
    '  *) echo "usage: bt launcher | profile <name> <url> | crawl <profile> <url> [name]" >&2; exit 2 ;;' \
    'esac' > /usr/local/bin/bt
# the launcher that runs on the host: it publishes the profile browser's ports on 127.0.0.1 (LOCAL_ONLY=true) or on every interface (false)
RUN printf '%s\n' \
    '#!/bin/bash' \
    '# prt-browsertrix: runs the prt-browsertrix image. Needs only Docker. See the top of the Dockerfile it came from.' \
    'set -euo pipefail' \
    'IMAGE="${BT_IMAGE:-prt-browsertrix}"; HOME_DIR="${BT_HOME:-$HOME/browsertrix}"' \
    'LOCAL_ONLY="${LOCAL_ONLY:-@@LOCAL_ONLY@@}"' \
    'mkdir -p "$HOME_DIR/profiles" "$HOME_DIR/crawls"' \
    'sub="${1:-help}"' \
    'if [ "$sub" = status ]; then' \
    '  echo "BT_HOME=$HOME_DIR"; echo "saved logins:"; ls -l "$HOME_DIR/profiles" | tail -n +2; echo "crawls:"; ls -1 "$HOME_DIR/crawls/collections" 2>/dev/null || true; exit 0' \
    'fi' \
    'args=(--rm -v "$HOME_DIR/profiles:/data/profiles" -v "$HOME_DIR/crawls:/data" --user "$(id -u):$(id -g)" -e HOME=/tmp -e BT_BEHAVIOR_TIMEOUT -e BT_TIMEOUT)' \
    'if [ "$sub" = profile ]; then' \
    '  if [ "$LOCAL_ONLY" = false ]; then' \
    '    bind="${BT_BIND:-0.0.0.0}"' \
    '    echo "Profile browser open to the LOCAL NETWORK, no password: http://$(hostname -I | awk "{print \$1}"):9223/  (closes in ${BT_PROFILE_MINUTES:-20} minutes)" >&2' \
    '  else' \
    '    bind="127.0.0.1"; echo "Profile browser on this machine only: http://localhost:9223/  (closes in ${BT_PROFILE_MINUTES:-20} minutes)" >&2' \
    '  fi' \
    '  args+=(-it -p "$bind:9222:9222" -p "$bind:9223:9223" -p "$bind:6080:6080")' \
    '  exec timeout --foreground "${BT_PROFILE_MINUTES:-20}m" docker run "${args[@]}" "$IMAGE" "$@"' \
    'fi' \
    'exec docker run "${args[@]}" "$IMAGE" "$@"' > /usr/local/share/prt-browsertrix-launcher
RUN sed -i "s/@@LOCAL_ONLY@@/${LOCAL_ONLY}/" /usr/local/share/prt-browsertrix-launcher && chmod +x /usr/local/bin/bt
WORKDIR /data
ENTRYPOINT ["/usr/local/bin/bt"]
