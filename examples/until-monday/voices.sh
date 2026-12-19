#!/bin/sh
set -eu
cd "$(dirname "$0")"
for f in mira1.aiff mira2.aiff rowan1.aiff rowan2.aiff mira.wav rowan.wav dialogue.wav; do
    if [ -e "$f" ]; then echo "Use a fresh folder. $f already exists." >&2; exit 1; fi
done
/usr/bin/say -v Samantha -r 166 -o mira1.aiff "You missed your train."
/usr/bin/say -v Daniel -r 145 -o rowan1.aiff "I know."
/usr/bin/say -v Samantha -r 171 -o mira2.aiff "There isn't another one till Monday."
/usr/bin/say -v Daniel -r 158 -o rowan2.aiff "I was counting on that."
/Applications/Blender.app/Contents/Resources/5.2/python/bin/python3.13 mix.py
