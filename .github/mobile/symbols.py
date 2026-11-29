#!/usr/bin/env python3
"""Writes the lib<x>.a.symbols manifests that native-image 25.6 reads beside every static JDK
archive, in the format of GraalVM's own lib/static manifests (mx_substratevm.py,
StaticLibrarySymbolsBuilder): "dependency:<lib>" lines, then the JNI entry points the archive
defines. GraalVM derives the dependencies from the dynamic library, which mobile targets do not
have, so they come from the archives themselves: a library depends on every other one that
defines a symbol it leaves undefined, except libjsig, which only interposes libc's signal
functions. libjvm is the SubstrateVM replacement and has none.

usage: symbols.py <nm command> <lib dir> <jdk libs...>
"""
import os
import shlex
import subprocess
import sys

nm = shlex.split(sys.argv[1])
lib_dir = sys.argv[2]
jdk_libs = sys.argv[3:]

JNI_PREFIXES = ('JNI_OnLoad_', 'JNI_OnUnload_', 'Java_')
JAVA_PREFIXES = JNI_PREFIXES + ('JDK_', 'JNU_', 'jio_', 'GetStringPlatformChars', 'getErrorString',
                                'getEncodingFromLangID', 'getJavaIDFromLangID')
JVM_PREFIXES = JNI_PREFIXES + ('JVM_', 'jio_')


def archive(lib):
    return os.path.join(lib_dir, 'lib' + lib + '.a')


def read_symbols(lib):
    defined, undefined = set(), set()
    out = subprocess.run(nm + ['-g', archive(lib)], check=True, capture_output=True, text=True).stdout
    for line in out.splitlines():
        tokens = line.split()
        if len(tokens) < 2 or len(tokens[-2]) != 1:
            continue
        kind, symbol = tokens[-2], tokens[-1]
        if symbol.startswith('_') and sys.platform == 'darwin':
            symbol = symbol[1:]
        if kind == 'U':
            undefined.add(symbol)
        elif kind.isupper():
            defined.add((kind, symbol))
    return defined, undefined


def write_manifest(lib, dependencies, symbols):
    content = ''.join('dependency:' + d + '\n' for d in sorted(dependencies))
    content += ''.join(s + '\n' for s in sorted(symbols))
    with open(archive(lib) + '.symbols', 'w', encoding='utf-8', newline='\n') as f:
        f.write(content)
    print(f'lib{lib}.a.symbols: {len(dependencies)} dependencies, {len(symbols)} symbols')


tables = {lib: read_symbols(lib) for lib in jdk_libs + ['jvm']}
providers = {lib: {s for _, s in defined} for lib, (defined, _) in tables.items() if lib != 'jsig'}

for lib in jdk_libs:
    defined, undefined = tables[lib]
    prefixes = JAVA_PREFIXES if lib == 'java' else JNI_PREFIXES
    symbols = {s for kind, s in defined if kind in ('T', 'W') and s.startswith(prefixes)}
    if lib == 'java':
        # The JDK excludes these libjava exports from STATIC_BUILD, the SubstrateVM libjvm has them
        symbols.update(('jio_fprintf', 'jio_snprintf'))
    dependencies = {other for other in providers if other != lib and undefined & providers[other]}
    write_manifest(lib, dependencies, symbols)

defined, _ = tables['jvm']
symbols = {s for kind, s in defined if kind in ('T', 'W') and s.startswith(JVM_PREFIXES)}
symbols.update(('JNI_CreateJavaVM', 'JNI_GetCreatedJavaVMs', 'JNI_GetDefaultJavaVMInitArgs'))
write_manifest('jvm', [], symbols)
