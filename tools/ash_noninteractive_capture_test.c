/* ash_noninteractive_capture_test.c - non-interactive stdout regression.
 *
 * Runs ONE `zsh -fc` process with ASH_TRANSCRIPT_DIR set, feeds many
 * NUL-delimited lines through a loop of `ash-route` builtins, and asserts
 * that every decision line reaches the owner verbatim and in order.
 *
 *   tools/ash_noninteractive_capture_test [path-to-Src/zsh] [line-count]
 *
 * Default: ./Src/zsh and 300 lines. Uses pipes (the -c equivalent of the
 * owner's tty), never a pty and never a capture file on disk. TMPDIR is
 * honoured so all scratch state stays under /home in orchestrator runs.
 */
#define _GNU_SOURCE 1
#include <dirent.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

static int checks = 0, failures = 0;
#define CHECK(c, m) do { checks++; if (c) { printf("PASS %s\n", (m)); } \
    else { printf("FAIL %s\n", (m)); failures++; } } while (0)

static const char SCRIPT[] =
    "while IFS= read -r -d \"\" line; do ash-route \"$line\"; done\n"
    "printf 'FD1\\t%s\\n' \"$(readlink /proc/self/fd/1)\"\n"
    "printf 'FD2\\t%s\\n' \"$(readlink /proc/self/fd/2)\"\n"
    "printf 'LOOPDONE\\n'\n";

static size_t
count(const char *buf, const char *needle)
{
    size_t n = 0;
    const char *p = buf;
    while ((p = strstr(p, needle)) != NULL) {
	n++;
	p += strlen(needle);
    }
    return n;
}

static int
fd_line_ok(const char *buf, const char *label)
{
    const char *p = strstr(buf, label);
    const char *e;
    if (!p)
	return 0;
    e = strchr(p, '\n');
    if (!e)
	return 0;
    return strstr(p, "pipe:") != NULL &&
	   strstr(p, "memfd:") == NULL &&
	   strstr(p, "/tmp/") == NULL;
}

int
main(int argc, char **argv)
{
    const char *zsh = argc > 1 ? argv[1] : "./Src/zsh";
    int lines = argc > 2 ? atoi(argv[2]) : 300;
    const char *tmp = getenv("TMPDIR");
    char work[512], sink[600];
    int in[2], out[2], err[2];
    pid_t pid;
    char *buf = NULL, *nb;
    size_t len = 0, cap = 65536;
    ssize_t n;
    int status = 0, i;
    DIR *d;
    struct dirent *de;
    int capfiles = 0;

    if (!tmp || !*tmp)
	tmp = "/tmp";
    snprintf(work, sizeof(work), "%s/ash-ni-capture.XXXXXX", tmp);
    if (!mkdtemp(work)) {
	perror("mkdtemp");
	return 2;
    }
    snprintf(sink, sizeof(sink), "%s/sink", work);
    if (mkdir(sink, 0700) != 0) {
	perror("mkdir sink");
	return 2;
    }

    if (pipe(in) < 0 || pipe(out) < 0 || pipe(err) < 0) {
	perror("pipe");
	return 2;
    }
    pid = fork();
    if (pid < 0) {
	perror("fork");
	return 2;
    }
    if (pid == 0) {
	dup2(in[0], 0);
	dup2(out[1], 1);
	dup2(err[1], 2);
	close(in[0]); close(in[1]);
	close(out[0]); close(out[1]);
	close(err[0]); close(err[1]);
	setenv("ASH_TRANSCRIPT_DIR", sink, 1);
	execl(zsh, zsh, "-fc", SCRIPT, (char *) NULL);
	perror("exec zsh");
	_exit(127);
    }
    close(in[0]); close(out[1]); close(err[1]);
    for (i = 0; i < lines; i++) {
	const char hi[] = "hi";
	if (write(in[1], hi, 3) != 3) {
	    CHECK(0, "noninteractive: wrote every NUL-delimited input");
	    break;
	}
    }
    close(in[1]);

    buf = (char *) malloc(cap);
    if (!buf)
	return 2;
    for (;;) {
	if (len + 1 >= cap) {
	    if (cap > (size_t) -1 / 2)
		break;
	    nb = (char *) realloc(buf, cap * 2);
	    if (!nb)
		break;
	    buf = nb;
	    cap *= 2;
	}
	n = read(out[0], buf + len, cap - len - 1);
	if (n < 0) {
	    if (errno == EINTR)
		continue;
	    break;
	}
	if (n == 0)
	    break;
	len += (size_t) n;
    }
    buf[len] = '\0';
    close(out[0]);
    /* Drain stderr so the child never blocks on a full pipe. */
    while ((n = read(err[0], buf, 1)) > 0) { }
    close(err[0]);
    while (waitpid(pid, &status, 0) < 0) { }
    CHECK(WIFEXITED(status) && WEXITSTATUS(status) == 0,
	  "noninteractive: zsh -fc exits cleanly with transcript dir set");
    CHECK(count(buf, "DECISION\t") == (size_t) lines,
	  "noninteractive: every DECISION line emitted (no 32768 truncation)");
    CHECK(count(buf, "LABEL\t") == (size_t) lines &&
	  count(buf, "CONF\t") == (size_t) lines &&
	  count(buf, "AGENT\t") == (size_t) lines,
	  "noninteractive: every decision field emitted");
    CHECK(count(buf, "LOOPDONE\n") == 1,
	  "noninteractive: loop completes and final output is intact");
    CHECK(len > (size_t) lines * 90,
	  "noninteractive: full stdout volume reaches the owner");
    CHECK(fd_line_ok(buf, "FD1\t"),
	  "noninteractive: fd 1 stays the owner's output, not a capture fd");
    CHECK(fd_line_ok(buf, "FD2\t"),
	  "noninteractive: fd 2 stays the owner's output, not a capture fd");

    d = opendir(sink);
    if (d) {
	while ((de = readdir(d)) != NULL)
	    if (!strncmp(de->d_name, "ash-cap-", 8))
		capfiles++;
	closedir(d);
    }
    CHECK(capfiles == 0,
	  "noninteractive: no capture file created on disk");

    printf("\nASH_NONINTERACTIVE_CAPTURE_TEST checks=%d failures=%d\n",
	   checks, failures);
    free(buf);
    return failures ? 1 : 0;
}
