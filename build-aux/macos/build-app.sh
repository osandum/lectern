#!/bin/sh
# Builds Lectern.app around an existing install of Lectern.
#
#   build-app.sh PYTHON VERSION LIBDIR OUT.app
#
# PYTHON  the python of the venv Lectern is installed in. Give a path that
#         survives upgrades (Homebrew's opt_libexec, not the Cellar), since
#         a copy of the .app in /Applications keeps pointing at it.
# VERSION goes into Info.plist.
# LIBDIR  where GLib, GTK and friends live (Homebrew's prefix/lib). The
#         typelibs name their libraries by bare filename, and dyld looks a
#         bare name up in the main executable's rpaths, so the launcher has
#         to carry this one -- as Homebrew's own python binary does.
#
# Needs python3-config for PYTHON's interpreter on PATH (or PYTHON_CONFIG),
# rsvg-convert, and macOS's iconutil.
set -eu

[ $# -eq 4 ] || { echo "usage: $0 PYTHON VERSION LIBDIR OUT.app" >&2; exit 2; }
PYTHON=$1 VERSION=$2 LIBDIR=$3 APP=$4
HERE=$(cd "$(dirname "$0")" && pwd)
SVG="$HERE/../../data/icons/hicolor/scalable/apps/io.github.osandum.Lectern.svg"
PYTHON_CONFIG=${PYTHON_CONFIG:-python3-config}

rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"

sed "s/@VERSION@/$VERSION/g" "$HERE/Info.plist" > "$APP/Contents/Info.plist"

# shellcheck disable=SC2046 # the configs' flags are meant to word-split
${CC:-cc} -O2 -o "$APP/Contents/MacOS/Lectern" \
    -DLECTERN_PYTHON="\"$PYTHON\"" \
    $("$PYTHON_CONFIG" --cflags --embed) \
    "$HERE/launcher.c" \
    $("$PYTHON_CONFIG" --ldflags --embed) \
    -Wl,-rpath,"$LIBDIR"
# python3-config's -g makes the compiler driver run dsymutil beside the
# executable; debug symbols have no business inside the bundle.
rm -rf "$APP/Contents/MacOS/Lectern.dSYM"

ICONSET=$(mktemp -d)/Lectern.iconset
mkdir -p "$ICONSET"
for size in 16 32 128 256 512; do
    rsvg-convert -w $size -h $size "$SVG" -o "$ICONSET/icon_${size}x${size}.png"
    rsvg-convert -w $((size * 2)) -h $((size * 2)) "$SVG" -o "$ICONSET/icon_${size}x${size}@2x.png"
done
iconutil -c icns -o "$APP/Contents/Resources/Lectern.icns" "$ICONSET"
rm -rf "$(dirname "$ICONSET")"
