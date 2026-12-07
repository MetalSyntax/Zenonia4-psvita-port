#!/usr/bin/env python3
"""Extra-language text packs for Zenonia 4 (assets/<spa|por>/data/*.zt1).

  python3 scripts/zt1_lang.py export es   # write/refresh translation templates
  python3 scripts/zt1_lang.py build  es   # pack them into build/translation/ux0/...
  python3 scripts/zt1_lang.py check  es [File...]  # validate templates (tokens, byte limits)
  python3 scripts/zt1_lang.py pack        # build es+pt -> build/zenonia4_vita_traduccion_ES_PT.zip
  python3 scripts/zt1_lang.py test        # self-check: identity repack == original

Sources are ALWAYS the untouched English files in zenonia-4-1-2-3/assets/eng/data/.
Templates live in zenonia4_translation/<lang>/<File>.json as a list of
{"en": ..., "tr": ...} (+ "i" = string index for Str*, "max" = byte limit).
Empty/missing "tr" = keep English.

Formats (verified against libgameDSO.so, Ghidra out_ghidra.c):
  .zt1  = u32 file_size, u32 decompressed_size, zlib stream
  GST   = "GST\\x01", u16 n, u16 offsets[n+1] (string starts + end), raw bytes
  GXL   = "GXL\\x01", u16 rec_size, u16 ncols, u16 nrec, u8 type[ncols], records
          (GVXLLoader::Create/GetChar): type 0-1 = 1 byte, 2-3 = 2, 4 = 4,
          >= 11 = NUL-padded text of type-10 bytes. Text cells are never XORed
          (ProcessCIH only touches type < 5) nor written (SetVal: numbers only).

  dialog = script/eng_dlg120208_2341.zt1 (CMvGameScriptMgr::LoadDialog/GetString):
          u32 n, u32 abs_offset[n], NUL-terminated strings; GetString strcpy()s one
          into a 0x800 buffer -> hard limit 2047 bytes.

English text is EUC-KR (GFA_SetStringFromKSC5601: "\\xa1\\xa6" = ellipsis). The font
has no accented Latin letters, so they are emitted as EUC-KR user-defined codes
0xC9A1+k (k = index in ACCENTS; loader/java.c decodes them, loader/font.c composes
base glyph + mark); a string that doesn't fit that way falls back to plain ASCII.
"""
import hashlib, json, os, re, struct, sys, unicodedata, zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, 'zenonia-4-1-2-3/assets/eng/data')
TPL = os.path.join(ROOT, 'zenonia4_translation')
OUT = os.path.join(ROOT, 'build/translation/ux0/data/zenonia-4/assets')
LANG_DIR = {'es': 'spa', 'pt': 'por'}  # must match langs[] in loader/config.c
SO = os.path.join(ROOT, 'lib/libgameDSO.so')
SO_MD5 = '98c34bc296b438b86570301f4bd710ee'  # .rodata range below is only valid for this build
SO_RODATA = (0x1770a8, 0x1770a8 + 0x14728)  # vaddr == file offset (first PT_LOAD at 0)
DLG = os.path.join(ROOT, 'zenonia-4-1-2-3/assets/script/eng_dlg120208_2341.zt1')
DLG_CHUNK = 430  # strings per template file Dlg_NN.json (parallel translators)
ACCENTS = 'áéíóúñüçãõâêôàÁÉÍÓÚÑÜÇÃÕÂÊÔÀ'  # order must match gfa_accents[] in loader/java.c
PUNCT = {'¡': b'\xa2\xae', '¿': b'\xa2\xaf'}  # standard KS X 1001, in the font
LIB = '_libgameDSO'  # template name for UI strings hardcoded in the .so
# Identifiers / file names / class names / format-only strings: never UI text.
SO_SKIP = re.compile(
    r'/|\\|\.[A-Za-z0-9]{2,4}$|^_|^\d+[A-Z][A-Za-z]+|^[A-Z0-9_]+$|^[a-z0-9_]+$'
    r'|^[A-Z][a-z]+[A-Z][A-Za-z0-9]*$|^[a-z]+[A-Z][A-Za-z0-9]*$|^[(]|^[A-Z]+[-_][A-Z0-9-]+'
    r'|^(Java_|JNI|GFA_|GL_|gl[A-Z]|Gs|Gx|Mv|Zn|CGs|CMv|CZn|GV)')
# Any '%' sequence is a printf conversion to the engine, any !X is markup.
TOKEN = re.compile(r'!c[0-9A-Fa-f]{6}|![A-Za-z]|%[ #+\-0-9.]*[A-Za-z%]?')


def zt1_read(path):
    d = open(path, 'rb').read()
    fsize, dsize = struct.unpack('<II', d[:8])
    u = zlib.decompress(d[8:])
    assert fsize == len(d) and dsize == len(u), path
    return bytearray(u)


def zt1_write(path, u):
    c = zlib.compress(bytes(u), 9)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as f:
        f.write(struct.pack('<II', len(c) + 8, len(u)) + c)


def gst_strings(u):
    n = struct.unpack_from('<H', u, 4)[0]
    t = struct.unpack_from('<%dH' % (n + 1), u, 6)
    return [bytes(u[t[i]:t[i + 1]]) for i in range(n)]


def gst_pack(strings):
    n = len(strings)
    offs, pos = [], 6 + 2 * (n + 1)
    for s in strings:
        offs.append(pos)
        pos += len(s)
    offs.append(pos)
    assert pos <= 0xFFFF, 'GST too big for u16 offsets'
    return bytearray(b'GST\x01' + struct.pack('<%dH' % (n + 2), n, *offs) + b''.join(strings))


def gxl_cells(u):
    """Yield (abs_offset, capacity_without_nul, text) for every non-empty text cell."""
    rs, nc, nr = struct.unpack_from('<HHH', u, 4)
    offs, o = [], 0
    for t in u[10:10 + nc]:
        offs.append((o, t - 10) if t > 10 else None)
        o += 1 if t < 2 else 2 if t < 4 else 4 if t == 4 else t - 10
    assert o == rs and 10 + nc + nr * rs == len(u), 'bad GXL'
    for r in range(nr):
        base = 10 + nc + r * rs
        for c in offs:
            if c:
                a = base + c[0]
                z = u.find(0, a, a + c[1])
                z = a + c[1] if z < 0 else z
                if z > a:
                    yield a, c[1] - 1, bytes(u[a:z])


def is_gxl_text(u):
    return u[:4] == b'GXL\x01' and any(t > 10 for t in u[10:10 + struct.unpack_from('<H', u, 6)[0]])


def ascii_fold(s):
    s = s.replace('¿', '').replace('¡', '').replace('º', 'o').replace('ª', 'a')
    s = s.replace('“', '"').replace('”', '"').replace('‘', "'").replace('’', "'").replace('…', '...').replace('–', '-').replace('—', '-')
    s = ''.join(ch for ch in unicodedata.normalize('NFKD', s) if not unicodedata.combining(ch))
    return s.encode('ascii', 'replace').decode('ascii')


def encode(s, accents=True):
    """Game bytes for a translation: accents as 0xC9xx codes, or folded to ASCII."""
    if not accents:
        return ascii_fold(s).encode()
    out = b''
    for ch in s:
        k = ACCENTS.find(ch)
        out += bytes((0xC9, 0xA1 + k)) if k >= 0 else PUNCT.get(ch) or ascii_fold(ch).encode()
    return out


def dlg_strings(u):
    n = struct.unpack_from('<I', u, 0)[0]
    o = list(struct.unpack_from('<%dI' % n, u, 4)) + [len(u)]
    return [bytes(u[o[i]:o[i + 1]]) for i in range(n)]


def dlg_pack(strings):
    pos, offs = 4 + 4 * len(strings), []
    for s in strings:
        offs.append(pos)
        pos += len(s)
    return bytearray(struct.pack('<%dI' % (len(strings) + 1), len(strings), *offs) + b''.join(strings))


def dlg_entries():
    out = []
    for i, s in enumerate(dlg_strings(zt1_read(DLG))):
        t = s.rstrip(b'\0')
        if re.search(rb'[A-Za-z]{2}', t):
            en = t.decode('euc-kr', 'replace')
            out.append({'i': i, 'en': en, 'max': min(2047, gst_max(t.decode('latin-1'))), 'tr': ''})
    return out


def gst_max(en):
    """Soft byte limit for Str* text: some callers copy it into fixed buffers."""
    return max(len(en) * 3 // 2, len(en) + 12)


def source_files():
    for f in sorted(os.listdir(SRC)):
        if f.endswith('.zt1') and not f.startswith('._'):
            u = zt1_read(os.path.join(SRC, f))
            if u[:4] == b'GST\x01' or is_gxl_text(u):
                yield f[:-4], u


def entries(name, u):
    """Translatable English strings of a source file, as template entries."""
    out, seen = [], set()
    if u[:4] == b'GST\x01':
        for i, s in enumerate(gst_strings(u)):
            t = s.rstrip(b'\0')
            if t and all(32 <= b < 127 or b >= 0xa1 for b in t) and re.search(rb'[A-Za-z]{2}', t):
                en = t.decode('euc-kr', 'replace')
                out.append({'i': i, 'en': en, 'max': gst_max(t.decode('latin-1')), 'tr': ''})
    else:
        for _, cap, t in gxl_cells(u):
            if all(32 <= b < 127 for b in t) and t not in seen and t != b'NULL' and re.search(rb'[A-Za-z]{2}', t):
                seen.add(t)
                out.append({'en': t.decode(), 'max': cap, 'tr': ''})
    return out


def so_entries():
    """English UI strings in .rodata: [{en, max, addrs}], max = smallest slot among copies."""
    d = open(SO, 'rb').read()
    assert hashlib.md5(d).hexdigest() == SO_MD5, 'unexpected libgameDSO.so'
    lo, hi = SO_RODATA
    ss = [(lo + m.start(), m.group()) for m in re.finditer(rb'[\x01-\xff]{2,}', d[lo:hi])
          if d[lo + m.end()] == 0]
    ents = {}
    for k, (o, t) in enumerate(ss):
        if not all(32 <= b < 127 for b in t):
            continue
        s = t.decode()
        if SO_SKIP.search(s) or not re.search(r'[A-Za-z]{2}', TOKEN.sub('', s)):
            continue
        nz = o + len(t)
        while nz < hi and d[nz] == 0:
            nz += 1
        cap = nz - o - 1  # up to the next non-NUL byte, minus our terminator
        if o % 4 == 0:     # standalone literal, 4-aligned: stay in its own word block
            cap = min(cap, (len(t) + 4) // 4 * 4 - 1)
        prev = o - ss[k - 1][0] if k else 0
        nxt = ss[k + 1][0] - o if k + 1 < len(ss) else 0
        if nxt and nxt == prev:  # member of a char[N] array
            cap = min(cap, nxt - 1)
        cap = max(cap, len(t))
        e = ents.setdefault(s, {'en': s, 'max': cap, 'addrs': [], 'tr': ''})
        e['max'] = min(e['max'], cap)
        e['addrs'].append('%x' % o)
    return list(ents.values())


def export(lang):
    files = [(n, entries(n, u)) for n, u in source_files()] + [(LIB, so_entries())]
    d = dlg_entries()
    files += [('Dlg_%02d' % (k // DLG_CHUNK), d[k:k + DLG_CHUNK]) for k in range(0, len(d), DLG_CHUNK)]
    for name, es in files:
        path = os.path.join(TPL, lang, name + '.json')
        old = {}
        if os.path.exists(path):
            old = {(e.get('i'), e['en']): e.get('tr', '') for e in json.load(open(path, encoding='utf-8'))}
        for e in es:
            e['tr'] = old.get((e.get('i'), e['en']), '')
        if not es:
            continue
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(es, f, ensure_ascii=False, indent=1)
        print('%-24s %4d strings' % (name, len(es)))


def checked(e, warn):
    """Game bytes of the translation (accents if they fit, else ASCII), or None = English.
    .so strings are always ASCII: tight slots, and they may be drawn as UTF-8."""
    tr = e.get('tr') or ''
    if not tr.strip() or tr == e['en']:
        return None
    if any(ord(ch) < 32 for ch in tr):
        warn('control chars in translation, keeping English: %r' % tr)
        return None
    if sorted(TOKEN.findall(tr)) != sorted(TOKEN.findall(e['en'])):
        warn('format tokens differ, keeping English: %r' % e['en'][:60])
        return None
    b = encode(tr, 'addrs' not in e)
    if len(b) > e['max']:
        b = encode(tr, False)
    if len(b) > e['max']:
        warn('too long (%d > %d), keeping English: %r' % (len(b), e['max'], tr[:60]))
        return None
    return b


def build(lang):
    out = os.path.join(OUT, LANG_DIR[lang], 'data')
    total = done = 0
    for name, u in source_files():
        tpl = os.path.join(TPL, lang, name + '.json')
        if not os.path.exists(tpl):
            continue
        warn = lambda m, name=name: print('  [%s] %s' % (name, m))
        ents = json.load(open(tpl, encoding='utf-8'))
        if u[:4] == b'GST\x01':
            strs = gst_strings(u)
            for e in ents:
                total += 1
                b = checked(e, warn)
                s = strs[e['i']]
                if b is not None and s.rstrip(b'\0').decode('euc-kr', 'replace') == e['en']:
                    strs[e['i']] = b + b'\0' * (len(s) - len(s.rstrip(b'\0')))
                    done += 1
            u = gst_pack(strs)
        else:
            tr = {}
            for e in ents:
                total += 1
                b = checked(e, warn)
                if b is not None:
                    tr[e['en'].encode()] = b
                    done += 1
            for a, cap, t in list(gxl_cells(u)):
                if t in tr:  # cap is per column; e['max'] was this column's
                    b = tr[t][:cap]
                    if (len(b) - len(b.rstrip(bytes(range(0x80, 0x100))))) % 2:
                        b = b[:-1]  # never leave half of a 2-byte code
                    u[a:a + cap + 1] = b + b'\0' * (cap + 1 - len(b))
        zt1_write(os.path.join(out, name + '.zt1'), u)
    chunks = sorted(f for f in os.listdir(os.path.join(TPL, lang)) if f.startswith('Dlg_') and f.endswith('.json'))
    if chunks:  # story dialogue, served by loader/java.c from <dir>/data/
        warn = lambda m: print('  [Dlg] %s' % m)
        strs = dlg_strings(zt1_read(DLG))
        for f in chunks:
            for e in json.load(open(os.path.join(TPL, lang, f), encoding='utf-8')):
                total += 1
                b = checked(e, warn)
                if b is not None and strs[e['i']].rstrip(b'\0').decode('euc-kr', 'replace') == e['en']:
                    strs[e['i']] = b + b'\0'
                    done += 1
        zt1_write(os.path.join(out, os.path.basename(DLG)), dlg_pack(strs))
    tpl = os.path.join(TPL, lang, LIB + '.json')
    if os.path.exists(tpl):  # read by loader/main.c lang_so_strings()
        warn = lambda m: print('  [%s] %s' % (LIB, m))
        with open(os.path.join(out, 'libstrings.txt'), 'w', newline='\n') as f:
            for e in json.load(open(tpl, encoding='utf-8')):
                total += 1
                b = checked(e, warn)
                if b is not None:
                    done += 1
                    for a in e['addrs']:
                        f.write('%s\t%d\t%s\t%s\n' % (a, e['max'], e['en'], b.decode()))
    print('%s: %d/%d strings translated -> %s' % (lang, done, total, out))


def check(lang, names):
    """Validate templates without building: rejected translations + untranslated count."""
    d = os.path.join(TPL, lang)
    for f in names or sorted(x[:-5] for x in os.listdir(d) if x.endswith('.json') and not x.startswith('._')):
        ents = json.load(open(os.path.join(d, f + '.json'), encoding='utf-8'))
        bad = []
        for e in ents:
            checked(e, bad.append)
        empty = sum(1 for e in ents if not (e.get('tr') or '').strip())
        print('%-24s %4d strings, %4d empty, %d rejected' % (f, len(ents), empty, len(bad)))
        for m in bad:
            print('   ', m)


def pack():
    import shutil, zipfile
    root = os.path.join(ROOT, 'build/translation')  # OUT = root/ux0/...
    shutil.rmtree(os.path.join(root, 'ux0'), ignore_errors=True)
    for lang in LANG_DIR:
        build(lang)
    zp = os.path.join(ROOT, 'build/zenonia4_vita_traduccion_ES_PT.zip')
    with zipfile.ZipFile(zp, 'w', zipfile.ZIP_DEFLATED) as z:
        for d, _, fs in os.walk(os.path.join(root, 'ux0')):
            for f in sorted(x for x in fs if not x.startswith('._')):
                z.write(os.path.join(d, f), os.path.relpath(os.path.join(d, f), root))
    print(zp)


def test():
    n = 0
    for f in sorted(os.listdir(SRC)):
        if not f.endswith('.zt1') or f.startswith('._'):
            continue
        u = zt1_read(os.path.join(SRC, f))
        if u[:4] == b'GST\x01':
            assert gst_pack(gst_strings(u)) == u, f
            n += 1
        elif is_gxl_text(u):
            for a, cap, t in gxl_cells(u):
                assert len(t) <= cap and not any(u[a + len(t): a + cap + 1]), (f, a, t)
            n += 1
    for e in so_entries():
        assert len(e['en']) <= e['max'], e
    u = zt1_read(DLG)
    assert dlg_pack(dlg_strings(u)) == u and all(len(x) <= 2048 for x in dlg_strings(u))
    assert encode('¿Acción, niño? ¡Ação!') == b'\xa2\xafAcci\xc9\xa4n, ni\xc9\xa6o? \xa2\xaeA\xc9\xa8\xc9\xa9o!', encode('¿Acción, niño? ¡Ação!')
    assert all(ch.encode('cp949', 'ignore') == b'' for ch in ACCENTS)  # not in the real table
    n += 1
    assert sorted(TOKEN.findall('%d% de !L!cFF0000x!')) == sorted(['%d', '% d', '!L', '!cFF0000'])
    assert ascii_fold('¿Qué pasó, niño? ¡Ação!') == 'Que paso, nino? Acao!'
    print('ok (%d tables)' % n)


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else ''
    if cmd in ('test', 'pack'):
        globals()[cmd]()
    elif cmd in ('export', 'build') and len(sys.argv) > 2 and sys.argv[2] in LANG_DIR:
        globals()[cmd](sys.argv[2])
    elif cmd == 'check' and len(sys.argv) > 2 and sys.argv[2] in LANG_DIR:
        check(sys.argv[2], sys.argv[3:])
    else:
        sys.exit(__doc__)
