# -*- coding: utf-8 -*-
"""多语言 (i18n) 支持 — 后端核心。
提供 get_locale() / t() / init_i18n()。
"""
from flask import session, request, g
from .translations import TRANSLATIONS

SUPPORTED_LANGUAGES = {'zh': '中文', 'en': 'English'}
DEFAULT_LANGUAGE = 'zh'


def get_locale():
    """语言检测优先级: session -> cookie -> Accept-Language -> 默认"""
    lang = session.get('language')
    if lang and lang in SUPPORTED_LANGUAGES:
        return lang
    # cookie
    from flask import request as req
    lang = req.cookies.get('language')
    if lang and lang in SUPPORTED_LANGUAGES:
        return lang
    # Accept-Language
    accept = req.headers.get('Accept-Language', '')
    for part in accept.split(','):
        code = part.split(';')[0].strip().lower()
        if code.startswith('zh'):
            return 'zh'
        if code.startswith('en'):
            return 'en'
    return DEFAULT_LANGUAGE


def _lookup(lang, key, **kwargs):
    table = TRANSLATIONS.get(lang, TRANSLATIONS[DEFAULT_LANGUAGE])
    text = table.get(key)
    if text is None:
        # fallback en -> key
        text = TRANSLATIONS.get('en', {}).get(key, key)
    if kwargs:
        for k, v in kwargs.items():
            text = text.replace('{%s}' % k, str(v))
    return text


def t(key, default=None, **kwargs):
    """翻译函数，Jinja2 filter 使用。default 参数在 key 缺失时返回。"""
    lang = get_locale()
    table = TRANSLATIONS.get(lang, {})
    text = table.get(key)
    if text is None:
        fallback = default if default is not None else key
        return fallback
    if kwargs:
        for k, v in kwargs.items():
            text = text.replace('{%s}' % k, str(v))
    return text


def init_i18n(app):
    app.jinja_env.filters['t'] = t
    app.jinja_env.globals['t'] = t
    app.jinja_env.globals['get_locale'] = get_locale
    app.jinja_env.globals['SUPPORTED_LANGUAGES'] = lambda: SUPPORTED_LANGUAGES