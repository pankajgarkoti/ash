/* ash_json.c - extraction helpers over the vendored jsmn tokenizer.
 *
 * We only ever need to pull a couple of fields out of a chat-completions or
 * Anthropic messages response, so a small path resolver is enough. There is
 * no JSON library, no allocation inside the tokenizer, and no runtime file
 * read. All returned strings are malloc'd.
 */
#include "ash_port.h"
#include "ash_jsmn.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* Tokenize into a freshly allocated array; *ntok receives the count. */
static jsmntok_t *
tokenize(const char *json, int *ntok)
{
    jsmn_parser p;
    jsmntok_t *toks;
    int n;

    jsmn_init(&p);
    n = jsmn_parse(&p, json, strlen(json), NULL, 0);
    if (n <= 0) {
	*ntok = 0;
	return NULL;
    }
    toks = (jsmntok_t *) malloc((size_t) n * sizeof(jsmntok_t));
    if (!toks) {
	*ntok = 0;
	return NULL;
    }
    jsmn_init(&p);
    if (jsmn_parse(&p, json, strlen(json), toks, (unsigned int) n) < 0) {
	free(toks);
	*ntok = 0;
	return NULL;
    }
    *ntok = n;
    return toks;
}

char *
ash_json_unescape(const char *src, size_t len)
{
    char *out = (char *) malloc(len + 1);
    size_t i, k = 0;
    if (!out)
	return NULL;
    for (i = 0; i < len; i++) {
	unsigned char c = (unsigned char) src[i];
	if (c == '\\' && i + 1 < len) {
	    unsigned char d = (unsigned char) src[++i];
	    switch (d) {
	    case 'n': out[k++] = '\n'; break;
	    case 't': out[k++] = '\t'; break;
	    case 'r': out[k++] = '\r'; break;
	    case 'b': out[k++] = '\b'; break;
	    case 'f': out[k++] = '\f'; break;
	    case '"': out[k++] = '"';  break;
	    case '\\': out[k++] = '\\'; break;
	    case '/': out[k++] = '/';  break;
	    case 'u':
		if (i + 4 < len) {
		    unsigned int cp = 0, j;
		    for (j = 0; j < 4; j++) {
			unsigned char h = (unsigned char) src[++i];
			cp <<= 4;
			if (h >= '0' && h <= '9') cp |= h - '0';
			else if (h >= 'a' && h <= 'f') cp |= h - 'a' + 10;
			else if (h >= 'A' && h <= 'F') cp |= h - 'A' + 10;
		    }
		    if (cp < 0x80) {
			out[k++] = (char) cp;
		    } else if (cp < 0x800) {
			out[k++] = (char) (0xC0 | (cp >> 6));
			out[k++] = (char) (0x80 | (cp & 0x3F));
		    } else {
			out[k++] = (char) (0xE0 | (cp >> 12));
			out[k++] = (char) (0x80 | ((cp >> 6) & 0x3F));
			out[k++] = (char) (0x80 | (cp & 0x3F));
		    }
		}
		break;
	    default:
		out[k++] = (char) d;
	    }
	} else {
	    out[k++] = (char) c;
	}
    }
    out[k] = '\0';
    return out;
}

/* Find the value token for a key inside an object token. */
static int
find_value(const char *json, jsmntok_t *toks, int ntok, int obj,
	   const char *key)
{
    int i, j;
    if (obj < 0 || obj >= ntok || toks[obj].type != JSMN_OBJECT)
	return -1;
    for (i = obj + 1; i < ntok; i++) {
	if (toks[i].parent != obj || toks[i].type != JSMN_STRING)
	    continue;
	if ((size_t) (toks[i].end - toks[i].start) == strlen(key) &&
	    strncmp(json + toks[i].start, key, toks[i].end - toks[i].start) == 0) {
	    /* The value is the first token whose parent is this key token. */
	    for (j = i + 1; j < ntok; j++) {
		if (toks[j].parent == i)
		    return j;
	    }
	    return -1;
	}
    }
    return -1;
}

/* Nth direct child of an array token. */
static int
array_nth(jsmntok_t *toks, int ntok, int arr, int want)
{
    int i, k = 0;
    if (arr < 0 || arr >= ntok || toks[arr].type != JSMN_ARRAY)
	return -1;
    for (i = arr + 1; i < ntok; i++) {
	if (toks[i].parent == arr) {
	    if (k == want)
		return i;
	    k++;
	}
    }
    return -1;
}

/* Resolve "a.b[0].c" to a token index. */
static int
resolve(const char *json, jsmntok_t *toks, int ntok, const char *path)
{
    int cur = 0;
    const char *p = path;
    char key[128];

    while (*p) {
	size_t kl = 0;
	/* key segment up to '.' or '[' */
	while (*p && *p != '.' && *p != '[' && kl < sizeof(key) - 1)
	    key[kl++] = *p++;
	key[kl] = '\0';
	if (kl) {
	    cur = find_value(json, toks, ntok, cur, key);
	    if (cur < 0)
		return -1;
	}
	/* any [N] suffixes */
	while (*p == '[') {
	    int idx = 0;
	    p++;
	    while (*p && *p >= '0' && *p <= '9') {
		idx = idx * 10 + (*p - '0');
		p++;
	    }
	    if (*p == ']')
		p++;
	    cur = array_nth(toks, ntok, cur, idx);
	    if (cur < 0)
		return -1;
	}
	if (*p == '.')
	    p++;
    }
    return cur;
}

static char *
token_string(const char *json, jsmntok_t *toks, int ntok, int t)
{
    if (t < 0 || t >= ntok)
	return NULL;
    if (toks[t].type == JSMN_STRING)
	return ash_json_unescape(json + toks[t].start,
				 (size_t) (toks[t].end - toks[t].start));
    if (toks[t].type == JSMN_PRIMITIVE)
	return ash_strndup(json + toks[t].start,
			   (size_t) (toks[t].end - toks[t].start));
    return NULL;
}

char *
ash_json_get(const char *json, const char *path)
{
    jsmntok_t *toks;
    int ntok, t;
    char *out;

    if (!json || !path)
	return NULL;
    toks = tokenize(json, &ntok);
    if (!toks)
	return NULL;
    t = resolve(json, toks, ntok, path);
    out = token_string(json, toks, ntok, t);
    free(toks);
    return out;
}

/* Path must resolve to an ARRAY of {"text": ...} parts; join their text. */
char *
ash_json_content_array(const char *json, const char *path)
{
    jsmntok_t *toks;
    int ntok, arr, i;
    char *buf = NULL;
    size_t len = 0, cap = 0;

    if (!json || !path)
	return NULL;
    toks = tokenize(json, &ntok);
    if (!toks)
	return NULL;
    arr = resolve(json, toks, ntok, path);
    if (arr >= 0 && toks[arr].type == JSMN_ARRAY) {
	for (i = arr + 1; i < ntok; i++) {
	    char *text;
	    int tv;
	    if (toks[i].parent != arr)
		continue;
	    tv = find_value(json, toks, ntok, i, "text");
	    text = token_string(json, toks, ntok, tv);
	    if (text) {
		ash_buf_add(&buf, &len, &cap, "%s", text);
		free(text);
	    }
	}
    }
    free(toks);
    if (!buf) {
	buf = (char *) malloc(1);
	if (buf)
	    buf[0] = '\0';
    }
    return buf;
}

/* True when path resolves to an array token (used by the provider to pick
 * the single-string vs multi-part response shape). */
int
ash_json_is_array(const char *json, const char *path)
{
    jsmntok_t *toks;
    int ntok, t, arr;
    if (!json || !path)
	return 0;
    toks = tokenize(json, &ntok);
    if (!toks)
	return 0;
    t = resolve(json, toks, ntok, path);
    arr = (t >= 0 && toks[t].type == JSMN_ARRAY);
    free(toks);
    return arr;
}
