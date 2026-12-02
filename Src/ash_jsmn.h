/* ash_jsmn.h - vendored minimal JSON tokenizer (jsmn, MIT license).
 *
 * Upstream: https://github.com/zserge/jsmn
 * Copyright (c) 2012 Serge Zaitsev
 *
 * Permission is hereby granted, free of charge, to any person obtaining a copy
 * of this software and associated documentation files (the "Software"), to deal
 * in the Software without restriction, including without limitation the rights
 * to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
 * copies of the Software, and to permit persons to whom the Software is
 * furnished to do so, subject to the following conditions:
 * The above copyright notice and this permission notice shall be included in
 * all copies or substantial portions of the Software.
 *
 * This is a header-only, allocation-free tokenizer. ash_json.c layers the
 * handful of extraction helpers ash needs on top of it. No libc JSON library,
 * no network, no runtime file reads.
 */
#ifndef ASH_JSMN_H
#define ASH_JSMN_H

#include <stddef.h>

#define JSMN_PARENT_LINKS 1
#define JSMN_STRICT 1

typedef enum {
    JSMN_UNDEFINED = 0,
    JSMN_OBJECT = 1,
    JSMN_ARRAY = 2,
    JSMN_STRING = 3,
    JSMN_PRIMITIVE = 4
} jsmntype_t;

enum jsmnerr {
    JSMN_ERROR_NOMEM = -1,
    JSMN_ERROR_INVAL = -2,
    JSMN_ERROR_PART = -3
};

typedef struct {
    jsmntype_t type;
    int start;
    int end;
    int size;
#ifdef JSMN_PARENT_LINKS
    int parent;
#endif
} jsmntok_t;

typedef struct {
    unsigned int pos;
    unsigned int toknext;
    int toksuper;
} jsmn_parser;

static void jsmn_init(jsmn_parser *parser)
{
    parser->pos = 0;
    parser->toknext = 0;
    parser->toksuper = -1;
}

static jsmntok_t *jsmn_alloc_token(jsmn_parser *parser, jsmntok_t *tokens,
				   unsigned int num_tokens)
{
    jsmntok_t *tok;
    if (parser->toknext >= num_tokens)
	return NULL;
    tok = &tokens[parser->toknext++];
    tok->start = tok->end = -1;
    tok->size = 0;
#ifdef JSMN_PARENT_LINKS
    tok->parent = -1;
#endif
    return tok;
}

static void jsmn_fill_token(jsmntok_t *token, jsmntype_t type,
			    int start, int end)
{
    token->type = type;
    token->start = start;
    token->end = end;
    token->size = 0;
}

static int jsmn_parse_primitive(jsmn_parser *parser, const char *js,
				size_t len, jsmntok_t *tokens,
				unsigned int num_tokens)
{
    jsmntok_t *token;
    unsigned int start = parser->pos;

    for (; parser->pos < len && js[parser->pos] != '\0'; parser->pos++) {
	switch (js[parser->pos]) {
	case ':':
	case '\t': case '\r': case '\n': case ' ':
	case ',': case ']': case '}':
	    goto found;
	}
	if (js[parser->pos] < 32 || js[parser->pos] >= 127) {
	    parser->pos = start;
	    return JSMN_ERROR_INVAL;
	}
    }
    parser->pos = start;
    return JSMN_ERROR_PART;
found:
    if (tokens == NULL) {
	parser->pos--;
	return 0;
    }
    token = jsmn_alloc_token(parser, tokens, num_tokens);
    if (token == NULL) {
	parser->pos = start;
	return JSMN_ERROR_NOMEM;
    }
    jsmn_fill_token(token, JSMN_PRIMITIVE, (int) start, (int) parser->pos);
#ifdef JSMN_PARENT_LINKS
    token->parent = parser->toksuper;
#endif
    parser->pos--;
    return 0;
}

static int jsmn_parse_string(jsmn_parser *parser, const char *js,
			     size_t len, jsmntok_t *tokens,
			     unsigned int num_tokens)
{
    jsmntok_t *token;
    unsigned int start = parser->pos;

    parser->pos++;
    for (; parser->pos < len && js[parser->pos] != '\0'; parser->pos++) {
	char c = js[parser->pos];
	if (c == '"') {
	    if (tokens == NULL) {
		return 0;
	    }
	    token = jsmn_alloc_token(parser, tokens, num_tokens);
	    if (token == NULL) {
		parser->pos = start;
		return JSMN_ERROR_NOMEM;
	    }
	    jsmn_fill_token(token, JSMN_STRING, (int) start + 1,
			    (int) parser->pos);
#ifdef JSMN_PARENT_LINKS
	    token->parent = parser->toksuper;
#endif
	    return 0;
	}
	if (c == '\\' && parser->pos + 1 < len) {
	    parser->pos++;
	    switch (js[parser->pos]) {
	    case '"': case '/': case '\\': case 'b':
	    case 'f': case 'r': case 'n': case 't':
		break;
	    case 'u':
		parser->pos += 4;
		if (parser->pos >= len) {
		    parser->pos = start;
		    return JSMN_ERROR_PART;
		}
		break;
	    default:
		parser->pos = start;
		return JSMN_ERROR_INVAL;
	    }
	}
    }
    parser->pos = start;
    return JSMN_ERROR_PART;
}

static int jsmn_parse(jsmn_parser *parser, const char *js, size_t len,
		      jsmntok_t *tokens, unsigned int num_tokens)
{
    int r;
    unsigned int i;
    jsmntok_t *token;
    int count = (int) parser->toknext;

    for (; parser->pos < len && js[parser->pos] != '\0'; parser->pos++) {
	char c;
	jsmntype_t type;
	c = js[parser->pos];
	switch (c) {
	case '{': case '[':
	    count++;
	    if (tokens == NULL)
		break;
	    token = jsmn_alloc_token(parser, tokens, num_tokens);
	    if (token == NULL)
		return JSMN_ERROR_NOMEM;
	    if (parser->toksuper != -1) {
		tokens[parser->toksuper].size++;
#ifdef JSMN_PARENT_LINKS
		token->parent = parser->toksuper;
#endif
	    }
	    token->type = (c == '{' ? JSMN_OBJECT : JSMN_ARRAY);
	    token->start = (int) parser->pos;
	    parser->toksuper = (int) parser->toknext - 1;
	    break;
	case '}': case ']':
	    if (tokens == NULL)
		break;
	    type = (c == '}' ? JSMN_OBJECT : JSMN_ARRAY);
#ifdef JSMN_PARENT_LINKS
	    {
		int j;
		for (j = (int) parser->toknext - 1; j >= 0; j--) {
		    if (tokens[j].start != -1 && tokens[j].end == -1) {
			if (tokens[j].type != type)
			    return JSMN_ERROR_INVAL;
			tokens[j].end = (int) parser->pos + 1;
			parser->toksuper = tokens[j].parent;
			break;
		    }
		}
	    }
#else
	    for (i = parser->toknext; i > 0; i--) {
		token = &tokens[i - 1];
		if (token->start != -1 && token->end == -1) {
		    if (token->type != type)
			return JSMN_ERROR_INVAL;
		    token->end = (int) parser->pos + 1;
		    parser->toksuper = (int) (i - 2);
		    break;
		}
	    }
#endif
	    break;
	case '"':
	    r = jsmn_parse_string(parser, js, len, tokens, num_tokens);
	    if (r < 0)
		return r;
	    count++;
	    if (parser->toksuper != -1 && tokens != NULL)
		tokens[parser->toksuper].size++;
	    break;
	case '\t': case '\r': case '\n': case ' ':
	    break;
	case ':':
	    parser->toksuper = (int) parser->toknext - 1;
	    break;
	case ',':
	    if (tokens != NULL && parser->toksuper != -1 &&
		tokens[parser->toksuper].type != JSMN_ARRAY &&
		tokens[parser->toksuper].type != JSMN_OBJECT) {
#ifdef JSMN_PARENT_LINKS
		parser->toksuper = tokens[parser->toksuper].parent;
#else
		for (i = parser->toknext; i > 0; i--) {
		    if (tokens[i - 1].type == JSMN_ARRAY ||
			tokens[i - 1].type == JSMN_OBJECT) {
			parser->toksuper = (int) (i - 1);
			break;
		    }
		}
#endif
	    }
	    break;
#ifdef JSMN_STRICT
	case '-': case '0': case '1': case '2': case '3': case '4':
	case '5': case '6': case '7': case '8': case '9':
	case 't': case 'f': case 'n':
	    if (tokens != NULL && parser->toksuper != -1) {
		jsmntok_t *t = &tokens[parser->toksuper];
		if (t->type == JSMN_OBJECT ||
		    (t->type == JSMN_STRING && t->size != 0)) {
		    return JSMN_ERROR_INVAL;
		}
	    }
	    /* fall through */
#else
	case '-': case '0': case '1': case '2': case '3': case '4':
	case '5': case '6': case '7': case '8': case '9':
	case 't': case 'f': case 'n':
#endif
	    r = jsmn_parse_primitive(parser, js, len, tokens, num_tokens);
	    if (r < 0)
		return r;
	    count++;
	    if (parser->toksuper != -1 && tokens != NULL)
		tokens[parser->toksuper].size++;
	    break;
#ifdef JSMN_STRICT
	default:
	    return JSMN_ERROR_INVAL;
#endif
	}
    }
    if (tokens != NULL) {
	for (i = parser->toknext; i > 0; i--) {
	    if (tokens[i - 1].start != -1 && tokens[i - 1].end == -1)
		return JSMN_ERROR_PART;
	}
    }
    return count;
}

#endif /* ASH_JSMN_H */
