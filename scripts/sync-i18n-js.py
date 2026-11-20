#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从后端 translations.py 全量生成前端 i18n.js 字典，保证 key 100% 一致"""
import json
import sys

sys.path.insert(0, '/root/ywsj-showcase/i18n')
from translations import TRANSLATIONS

zh = TRANSLATIONS['zh']
en = TRANSLATIONS['en']

# 确保 en 有 zh 的全部 key（缺的补齐）
for k, v in zh.items():
    if k not in en:
        en[k] = v

def js_dict(d):
    """生成 JS 对象字面量，保持 JSON 格式"""
    return json.dumps(d, ensure_ascii=False, indent=2)

tpl = """/* 前端多语言模块 ywsj-showcase */
/* ⚠️ 此文件由 i18n/translations.py 自动生成，勿手改！运行:
   python3 /root/ywsj-showcase/scripts/sync-i18n-js.py 重新生成 */
const I18N = (() => {
  const TR = {
    zh: %s,
    en: %s,
  };
  let lang = 'zh';
  try { lang = localStorage.getItem('showcase_lang') || 'zh'; } catch (e) {}
  function t(key, params) {
    let text = (TR[lang] && TR[lang][key]) || key;
    if (params) for (const k in params) text = text.replace('{' + k + '}', params[k]);
    return text;
  }
  function setLang(l) {
    lang = l;
    try { localStorage.setItem('showcase_lang', l); } catch (e) {}
  }
  return { t, setLang, get lang() { return lang; } };
})();
"""

with open('/root/ywsj-showcase/static/js/i18n.js', 'w') as f:
    f.write(tpl % (js_dict(zh), js_dict(en)))

print(f"✅ 同步完成: zh {len(zh)} keys, en {len(en)} keys")
print(f"前端 i18n.js 大小: {__import__('os').path.getsize('/root/ywsj-showcase/static/js/i18n.js')} bytes")