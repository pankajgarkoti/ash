# same-shell regression: sourced INSIDE a real interactive ash process.
#
# The wrapper (ash/same-shell-test.sh) launches `zsh -fi` on a pty, passes a
# fake agent reply that proposes a cd, an export, a plain output command and a
# failing command, then sources this file. Everything below runs in the very
# same zsh process the owner's prompt lives in. If the agent command had been
# forked to /bin/sh, the AFTER line would still show the old directory and an
# empty marker, and the test would fail.
emulate -L zsh
setopt NO_ERREXIT

: "${ASH_SAME_TEST_DIR:?ASH_SAME_TEST_DIR must be set}"
: "${ASH_SAME_EXPECT:?ASH_SAME_EXPECT must be set}"

report="$ASH_SAME_TEST_DIR/report.same"
result="$ASH_SAME_TEST_DIR/result.same"

print -r -- "START=$PWD" > "$report"

ash-ask '? switch to /tmp and export a marker'

# Deliberately run AFTER the turn, in the same process, not inside a propose.
print -r -- "AFTER=$PWD|$ASH_SAME_MARK" > "$result"
print -r -- "AFTER=$PWD|$ASH_SAME_MARK" >> "$report"
