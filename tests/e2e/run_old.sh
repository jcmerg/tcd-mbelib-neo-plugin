#!/bin/bash
# Group mbelib-old: tcd-a with this plugin as of 1.0.2 (D-Star and DMR, no P25), from the
# group's image (Dockerfile.old, /usr/local/lib/tcd/old/), next to tcd's own OP25 and Codec2:
#   old  P25 has only op25 to choose and runs on it (test_mbelib_p25.py, P25_CONFIG=old)
#   bad  CodecP25 = mbelib-neo with that plugin: tcd has to stop and name it
# Run by run_all.sh with the environment of urfd-ng's tests/e2e/lib/discover.sh (e2e_env):
#   run_old.sh <stack>
# The stack's tcd-a stops, a tcd from the image takes its place on the same config
# directory (variants/<config>.ini applied to it); tcd.ini is put back at the end.
# Results: out/results/mbelib-old/.
set -e
stack=$1
here=$E2E_DIR
plugin=$(basename "$(cd "$here/../.." && pwd)")
cfg=$E2E_ROOT/out/stacks/$stack/config/tcd-a
res=$E2E_ROOT/out/results/mbelib-old
old=$E2E_PROJECT-mbelib-old
[ -n "$E2E_IMAGE" ] || { echo "run_old.sh: no E2E_IMAGE (build.sh builds it)" >&2; exit 1; }
command cp -f "$cfg/tcd.ini" "$cfg/tcd.ini.orig"
cleanup() {
    docker rm -f "$old" >/dev/null 2>&1 || true
    command cp -f "$cfg/tcd.ini.orig" "$cfg/tcd.ini" && command rm -f "$cfg/tcd.ini.orig"
}
trap cleanup EXIT
start() {   # <config>: tcd from the image with tcd.ini and variants/<config>.ini
    docker rm -f "$old" >/dev/null 2>&1 || true
    command cp -f "$cfg/tcd.ini.orig" "$cfg/tcd.ini"
    python3 -I "$E2E_ROOT/tools/ini_patch.py" "$cfg/tcd.ini" "$here/variants/$1.ini"
    docker run -d --name "$old" --network "container:$E2E_URFD_A" --cap-add SYS_NICE \
        -v "$cfg:/usr/local/etc/tcd" "$E2E_IMAGE" >/dev/null
}
docker stop "$E2E_TCD_A" >/dev/null
mkdir -p "$res"
rc=0

echo "=== mbelib-old old"
start old
for i in $(seq 1 30); do docker logs "$old" 2>&1 | grep -q "opened for module" && break; sleep 1; done
sleep 3
"$E2E_ROOT/stack.sh" exec "$stack" env P25_CONFIG=old P25_INI="/e2e/out/stacks/$stack/config/tcd-a/tcd.ini" \
    pytest -q "/e2e/plugins/$plugin/test_mbelib_p25.py" -p no:cacheprovider || rc=1
docker logs "$old" > "$res/tcd-old.log" 2>&1 || true

echo "=== mbelib-old bad"
start bad
for i in $(seq 1 20); do [ "$(docker inspect -f '{{.State.Status}}' "$old")" = exited ] && break; sleep 1; done
state=$(docker inspect -f '{{.State.Status}} {{.State.ExitCode}}' "$old")
log=$(docker logs "$old" 2>&1 | grep "CodecP25" || true)
echo "$state | $log" | tee "$res/bad.txt"
if [ "${state%% *}" = exited ] && [ "${state##* }" != 0 ] && echo "$log" | grep -q mbelib-neo; then
    echo "bad: PASS"
else
    echo "bad: FAIL"; rc=1
fi
exit $rc
