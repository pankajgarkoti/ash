/* ash_attach.c - ASH_ATTACH input, allowlist, bounds and wire parts.
 *
 * The shell-facing mechanism is deliberately tiny: export ASH_ATTACH with
 * one or more ':' separated paths before an ask. A regular readable file is
 * decoded into a bounded base64 payload; a directory becomes a directory
 * text part. MIME comes from the extension, with an explicit allowlist so an
 * unknown or oversized file is rejected clearly instead of being sent.
 *
 * Shape follows opencode's to-llm-message.ts: an image is a text part
 * "Attached file: <path>" plus a media part. text/plain is a text part with
 * the decoded UTF-8 body. All byte counts are decoded bytes, so base64
 * expansion can never push one image past the transcript bound.
 */
#include "ash_port.h"

#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/stat.h>
#include <unistd.h>

static const char *b64_alpha =
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";

static char *
b64_encode(const unsigned char *src, size_t len)
{
    size_t out_len = ((len + 2) / 3) * 4;
    char *out = (char *) malloc(out_len + 1);
    size_t i = 0, o = 0;
    if (!out)
	return NULL;
    while (i + 2 < len) {
	unsigned int n = ((unsigned int) src[i] << 16) |
			 ((unsigned int) src[i + 1] << 8) |
			 (unsigned int) src[i + 2];
	out[o++] = b64_alpha[(n >> 18) & 63];
	out[o++] = b64_alpha[(n >> 12) & 63];
	out[o++] = b64_alpha[(n >> 6) & 63];
	out[o++] = b64_alpha[n & 63];
	i += 3;
    }
    if (i < len) {
	unsigned int n = (unsigned int) src[i] << 16;
	if (i + 1 < len)
	    n |= (unsigned int) src[i + 1] << 8;
	out[o++] = b64_alpha[(n >> 18) & 63];
	out[o++] = b64_alpha[(n >> 12) & 63];
	out[o++] = (i + 1 < len) ? b64_alpha[(n >> 6) & 63] : '=';
	out[o++] = '=';
    }
    out[o] = '\0';
    return out;
}

static int
b64_val(unsigned char c)
{
    if (c >= 'A' && c <= 'Z') return c - 'A';
    if (c >= 'a' && c <= 'z') return c - 'a' + 26;
    if (c >= '0' && c <= '9') return c - '0' + 52;
    if (c == '+') return 62;
    if (c == '/') return 63;
    return -1;
}

/* Returns decoded byte count, or -1 on a malformed payload. */
static long long
b64_decode(const char *src, unsigned char *out, size_t outcap)
{
    size_t i, o = 0;
    unsigned int acc = 0;
    int bits = 0;
    if (!src)
	return -1;
    for (i = 0; src[i]; i++) {
	int v = b64_val((unsigned char) src[i]);
	if (v < 0) {
	    if (src[i] == '=' || isspace((unsigned char) src[i]))
		continue;
	    return -1;
	}
	acc = (acc << 6) | (unsigned int) v;
	bits += 6;
	if (bits >= 8) {
	    bits -= 8;
	    if (o >= outcap)
		return -1;
	    out[o++] = (unsigned char) ((acc >> bits) & 0xff);
	}
    }
    return (long long) o;
}

static const char *
mime_for_path(const char *path, int is_dir)
{
    const char *dot;
    char ext[16];
    size_t n;
    if (is_dir)
	return "application/x-directory";
    dot = strrchr(path, '.');
    if (!dot || dot == path)
	return NULL;
    n = strlen(dot + 1);
    if (n >= sizeof(ext))
	return NULL;
    {
	size_t i;
	for (i = 0; i < n; i++)
	    ext[i] = (char) tolower((unsigned char) dot[i + 1]);
	ext[n] = '\0';
    }
    if (!strcmp(ext, "png"))  return "image/png";
    if (!strcmp(ext, "jpg") || !strcmp(ext, "jpeg")) return "image/jpeg";
    if (!strcmp(ext, "gif"))  return "image/gif";
    if (!strcmp(ext, "webp")) return "image/webp";
    if (!strcmp(ext, "txt") || !strcmp(ext, "md")  ||
	!strcmp(ext, "c")   || !strcmp(ext, "h")   ||
	!strcmp(ext, "cc")  || !strcmp(ext, "cpp") ||
	!strcmp(ext, "sh")  || !strcmp(ext, "zsh") ||
	!strcmp(ext, "json") || !strcmp(ext, "csv") ||
	!strcmp(ext, "log") || !strcmp(ext, "yaml") ||
	!strcmp(ext, "yml") || !strcmp(ext, "xml") ||
	!strcmp(ext, "py")  || !strcmp(ext, "js")  ||
	!strcmp(ext, "ts"))
	return "text/plain";
    return NULL;
}

void
ash_msg_init(ash_msg_t *m)
{
    if (!m)
	return;
    memset(m, 0, sizeof(*m));
}

void
ash_msg_media_free(ash_msg_t *m)
{
    int i;
    if (!m)
	return;
    for (i = 0; i < m->n_media; i++)
	free(m->media[i].data);
    m->n_media = 0;
}

void
ash_attach_list_init(ash_attach_list_t *a)
{
    if (a)
	memset(a, 0, sizeof(*a));
}

void
ash_attach_list_free(ash_attach_list_t *a)
{
    int i;
    if (!a)
	return;
    for (i = 0; i < a->n; i++)
	free(a->items[i].b64);
    memset(a, 0, sizeof(*a));
}

static void
trim_path(char *s)
{
    char *p = s;
    size_t k;
    while (*p == ' ' || *p == '\t' || *p == '\r' || *p == '\n')
	p++;
    memmove(s, p, strlen(p) + 1);
    k = strlen(s);
    while (k && (s[k - 1] == ' ' || s[k - 1] == '\t' ||
		 s[k - 1] == '\r' || s[k - 1] == '\n'))
	s[--k] = '\0';
}

int
ash_attach_list_load(ash_attach_list_t *a, char *err, size_t errcap)
{
    char *spec, *p;
    int count = 0;
    if (err && errcap)
	err[0] = '\0';
    if (!a)
	return -1;
    spec = ash_env("ASH_ATTACH");
    if (!spec || !*spec) {
	free(spec);
	return 0;
    }
    p = spec;
    while (*p && count < ASH_ATTACH_MAX_PATHS) {
	char *sep = p;
	char path[1024];
	struct stat st;
	const char *mime;
	size_t n;
	unsigned char *raw = NULL;
	char *b64;
	ash_attach_t *item;
	while (*sep && *sep != ':' && *sep != ',')
	    sep++;
	n = (size_t) (sep - p);
	if (n >= sizeof(path)) {
	    snprintf(err, errcap, "ash: attachment path too long (max %zu bytes)",
		     sizeof(path) - 1);
	    free(spec);
	    return -1;
	}
	memcpy(path, p, n);
	path[n] = '\0';
	trim_path(path);
	p = *sep ? sep + 1 : sep;
	if (!*path)
	    continue;
	if (stat(path, &st) != 0) {
	    snprintf(err, errcap, "ash: attachment not found: %s", path);
	    free(spec);
	    return -1;
	}
	mime = mime_for_path(path, S_ISDIR(st.st_mode));
	if (!mime) {
	    snprintf(err, errcap,
		     "ash: unsupported attachment type: %s (allowed: "
		     "png, jpg, jpeg, gif, webp, text files, directories)",
		     path);
	    free(spec);
	    return -1;
	}
	if (!S_ISDIR(st.st_mode) && !S_ISREG(st.st_mode)) {
	    snprintf(err, errcap, "ash: attachment is not a regular file: %s", path);
	    free(spec);
	    return -1;
	}
	if (S_ISREG(st.st_mode) && access(path, R_OK) != 0) {
	    snprintf(err, errcap, "ash: attachment is not readable: %s", path);
	    free(spec);
	    return -1;
	}
	if (st.st_size > ASH_ATTACH_MAX_BYTES) {
	    snprintf(err, errcap,
		     "ash: attachment too large: %s is %lld bytes, cap is %d",
		     path, (long long) st.st_size, ASH_ATTACH_MAX_BYTES);
	    free(spec);
	    return -1;
	}
	if (S_ISREG(st.st_mode)) {
	    FILE *f = fopen(path, "rb");
	    long long got;
	    if (!f) {
		snprintf(err, errcap, "ash: cannot open attachment: %s", path);
		free(spec);
		return -1;
	    }
	    raw = (unsigned char *) malloc((size_t) st.st_size + 1);
	    if (!raw) {
		fclose(f);
		snprintf(err, errcap, "ash: out of memory reading attachment: %s", path);
		free(spec);
		return -1;
	    }
	    got = (long long) fread(raw, 1, (size_t) st.st_size, f);
	    fclose(f);
	    if (got != (long long) st.st_size) {
		free(raw);
		snprintf(err, errcap, "ash: short read on attachment: %s", path);
		free(spec);
		return -1;
	    }
	}
	b64 = b64_encode(raw ? raw : (const unsigned char *) "", raw ? (size_t) st.st_size : 0);
	free(raw);
	if (!b64) {
	    snprintf(err, errcap, "ash: out of memory encoding attachment: %s", path);
	    free(spec);
	    return -1;
	}
	item = &a->items[count++];
	snprintf(item->kind, sizeof(item->kind), "%s",
		 S_ISDIR(st.st_mode) ? "directory"
		 : (!strcmp(mime, "text/plain") ? "text" : "image"));
	snprintf(item->mime, sizeof(item->mime), "%s", mime);
	snprintf(item->name, sizeof(item->name), "%.255s", path);
	item->bytes = S_ISDIR(st.st_mode) ? 0 : st.st_size;
	item->b64 = b64;
	a->n = count;   /* keep the free path valid on a later rejection */
    }
    if (*p) {
	snprintf(err, errcap, "ash: too many attachments (max %d)",
		 ASH_ATTACH_MAX_PATHS);
	free(spec);
	return -1;
    }
    a->n = count;
    free(spec);
    return 0;
}

static void
msg_append(ash_msg_t *m, const char *s)
{
    char *buf = NULL;
    size_t len = 0, cap = 0;
    ash_buf_add(&buf, &len, &cap, "%s%s", m->content ? m->content : "", s);
    free(m->content);
    m->content = buf;
}

int
ash_msg_add_attachment(ash_msg_t *m, const ash_attach_t *att)
{
    int i;
    char *buf;
    if (!m || !att)
	return -1;
    if (!strcmp(att->mime, "image/png") || !strcmp(att->mime, "image/jpeg") ||
	!strcmp(att->mime, "image/gif") || !strcmp(att->mime, "image/webp")) {
	for (i = 0; i < m->n_media; i++) {
	    if (!strcmp(m->media[i].mime, att->mime) &&
		!strcmp(m->media[i].name, att->name) &&
		m->media[i].data && att->b64 &&
		!strcmp(m->media[i].data, att->b64))
		return 0;  /* same payload, deduped */
	}
	{
	    size_t len = strlen(att->name) + 64;
	    buf = (char *) malloc(len);
	    if (!buf)
		return -1;
	    snprintf(buf, len, "\n\nAttached file: %s", att->name);
	    msg_append(m, buf);
	    free(buf);
	}
	if (m->n_media >= ASH_MSG_MAX_MEDIA)
	    return -1;
	snprintf(m->media[m->n_media].mime, sizeof(m->media[0].mime), "%s",
		 att->mime);
	snprintf(m->media[m->n_media].name, sizeof(m->media[0].name), "%s",
		 att->name);
	m->media[m->n_media].data = ash_strdup(att->b64 ? att->b64 : "");
	m->n_media++;
	return 0;
    }
    if (!strcmp(att->mime, "application/x-directory")) {
	size_t len = strlen(att->name) + 64;
	buf = (char *) malloc(len);
	if (!buf)
	    return -1;
	snprintf(buf, len, "\n\nAttached directory: %s", att->name);
	msg_append(m, buf);
	free(buf);
	return 0;
    }
    if (!strcmp(att->mime, "text/plain")) {
	unsigned char *raw = (unsigned char *) malloc((size_t) att->bytes + 1);
	long long n = raw ? b64_decode(att->b64 ? att->b64 : "", raw,
				       (size_t) att->bytes) : -1;
	char *text, *clean;
	size_t len;
	if (raw && n >= 0) {
	    raw[n] = '\0';
	    clean = ash_clean_and_redact((const char *) raw);
	    text = clean ? clean : ash_strdup("");
	} else {
	    text = ash_strdup("");
	}
	free(raw);
	len = strlen(att->name) + strlen(text) + 80;
	buf = (char *) malloc(len);
	if (!buf) {
	    free(text);
	    return -1;
	}
	snprintf(buf, len, "\n\nAttached file: %s\n\n%s", att->name, text);
	msg_append(m, buf);
	free(buf);
	free(text);
	return 0;
    }
    return -1;
}

void
ash_transcript_attachment(const ash_attach_t *att)
{
    char *fields = NULL;
    size_t fl = 0, fc = 0;
    char *k, *m, *n, *d;
    if (!att)
	return;
    k = ash_json_escape(att->kind);
    m = ash_json_escape(att->mime);
    n = ash_json_escape(att->name);
    d = ash_json_escape(att->b64 ? att->b64 : "");
    ash_buf_add(&fields, &fl, &fc, "\"attachment_kind\":\"%s\"", k ? k : "");
    ash_buf_add(&fields, &fl, &fc, ",\"mime\":\"%s\"", m ? m : "");
    ash_buf_add(&fields, &fl, &fc, ",\"bytes\":%lld", att->bytes);
    ash_buf_add(&fields, &fl, &fc, ",\"name\":\"%s\"", n ? n : "");
    ash_buf_add(&fields, &fl, &fc, ",\"data\":\"%s\"", d ? d : "");
    ash_transcript_agent("attachment", fields);
    free(k); free(m); free(n); free(d); free(fields);
}
