"""Aynı tarama sırasını C'de hesaplar; rastgele sayılar Python'da kalır."""
import ctypes
import hashlib
import os
from pathlib import Path
import platform
import shlex
import subprocess
import tempfile

SOURCE = Path(__file__).with_name('search_native.c')
_LIBRARY = None
_DATA = None
_ORIGINALS = None


def build():
    """Yerel C derleyicisiyle derler; çıktı kaynak koddan ayrı önbellektedir."""
    global _LIBRARY
    if _LIBRARY is not None:
        return _LIBRARY
    compiler = shlex.split(os.environ.get('CC', 'cc'))
    version = subprocess.check_output(compiler + ['--version'], text=True).splitlines()[0]
    flags = ['-O3', '-std=c99', '-fPIC', '-shared']
    if platform.system() == 'Darwin':
        flags += ['-Wl,-install_name,cdels_search_native_v1']
    identity = hashlib.sha256(SOURCE.read_bytes() + repr((compiler, version, flags, platform.machine())).encode()).hexdigest()
    cache = Path(tempfile.gettempdir()) / 'cdels-native' / identity
    cache.mkdir(parents=True, exist_ok=True)
    library = cache / 'search_native.so'
    if not library.exists():
        # Her derleme ayrı dosyaya yazılır; yarım kitaplık yüklenmez.
        fd, temporary = tempfile.mkstemp(suffix='.so', dir=cache)
        os.close(fd)
        try:
            subprocess.run(compiler + flags + [str(SOURCE), '-o', temporary], check=True)
            os.replace(temporary, library)
        finally:
            Path(temporary).unlink(missing_ok=True)
    loaded = ctypes.CDLL(str(library))
    for name in ('search_swap', 'search_relocate'):
        fn = getattr(loaded, name)
        fn.argtypes = [ctypes.POINTER(ctypes.c_int64)] * 4 + [ctypes.c_int64] * 3
        fn.restype = ctypes.c_int
    _LIBRARY = (loaded, {'backend': 'native_c_v1', 'compiler': version, 'flags': flags,
                         'source_sha256': hashlib.sha256(SOURCE.read_bytes()).hexdigest(),
                         'binary_sha256': hashlib.sha256(library.read_bytes()).hexdigest()})
    return _LIBRARY


def _calculate(name, routes, distances, demands, capacity):
    global _DATA
    library, _ = build()
    # Veri matrisi koşu boyunca değişmez; her adayda yeniden çevrilmez.
    if _DATA is None or _DATA[0] is not distances or _DATA[1] is not demands:
        n = len(demands)
        if set(demands) != set(range(n)) or any(not isinstance(demands[i], int) or abs(demands[i]) > 10**9 for i in range(n)):
            raise ValueError('C araması ardışık müşteri kimlikleri ve tamsayı yükler bekler.')
        flat = [distances[i][j] for i in range(n) for j in range(n)]
        if any(not isinstance(x, int) or abs(x) > 10**9 for x in flat) or n > 100000:
            raise ValueError('C araması güvenli aralıktaki tamsayı mesafeleri bekler.')
        _DATA = distances, demands, n, (ctypes.c_int64 * (n*n))(*flat), (ctypes.c_int64 * n)(*(demands[i] for i in range(n)))
    _, _, n, matrix, loads = _DATA
    k = len(routes)
    if not k:
        return []
    if not isinstance(capacity, int) or abs(capacity) > 10**9:
        raise ValueError('Kapasite güvenli aralıkta tamsayı olmalı.')
    visited = [c for route in routes for c in route]
    if len(visited) >= n or len(set(visited)) != len(visited) or any(not isinstance(c, int) or c <= 0 or c >= n for c in visited):
        raise ValueError('C araması geçerli, tekrarsız müşteri kimlikleri bekler.')
    buffer = (ctypes.c_int64 * (k*n))()
    lengths = (ctypes.c_int64 * k)(*(len(route) for route in routes))
    for r, route in enumerate(routes):
        for p, customer in enumerate(route):
            buffer[r*n+p] = customer
    status = getattr(library, name)(buffer, lengths, matrix, loads, n, k, capacity)
    if status == -1:
        raise MemoryError('C yerel arama belleği ayrılamadı.')
    if status:
        raise RuntimeError('C yerel arama geçersiz durum bildirdi.')
    return [[int(buffer[r*n+p]) for p in range(lengths[r])] for r in range(k)]


def swap_search(routes, distances, demands, capacity):
    return _calculate('search_swap', routes, distances, demands, capacity)


def relocate_search(routes, distances, demands, capacity):
    return _calculate('search_relocate', routes, distances, demands, capacity)


def enable():
    """Yerel aramanın iki saf hesabını değiştirir; onarımın RNG akışı korunur."""
    global _ORIGINALS
    import local_search
    _, info = build()
    if _ORIGINALS is None:
        _ORIGINALS = local_search.swap_search, local_search.relocate_search
    local_search.swap_search = swap_search
    local_search.relocate_search = relocate_search
    return dict(info)


def disable():
    import local_search
    if _ORIGINALS is not None:
        local_search.swap_search, local_search.relocate_search = _ORIGINALS
