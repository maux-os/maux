"""Doubles whose exact value lies extremely close to a P-significant-digit
rounding tie (Paxson-style, by continued fractions): m * 2^k ~ (2n+1)/2 *
10^q, so m/(2n+1) ~ 10^q / 2^(k+1).  Emits 'fmt <repr> %.<P-1>e' and
'%.<P>g' lines.  usage: gen_printhard.py P KMIN KMAX [MAXPER]"""
import sys
from fractions import Fraction as F


def convergents(x, n=200):
    a = []
    h0, h1, k0, k1 = 0, 1, 1, 0
    for _ in range(n):
        ai = x.numerator // x.denominator
        h0, h1 = h1, ai * h1 + h0
        k0, k1 = k1, ai * k1 + k0
        yield F(h1, k1), ai, (h0, k0)
        fr = x - ai
        if fr == 0:
            return
        x = 1 / fr


def lines(P, kmin, kmax, maxper=3):
    """'fmt <repr> %.<P-1>e' and '%.<P>g' lines for doubles m*2^k (k in [kmin, kmax)) whose
    exact value lies extremely close to a P-digit rounding tie (the N0d review's
    gen_printhard.py, kept as a module)."""
    out = []
    for k in range(kmin, kmax):
        # value range of m*2^k: [2^(k+52), 2^(k+53)); ties (2n+1)/2*10^q with n of P digits
        lo = F(2) ** (k + 52) if k + 52 >= 0 else F(1, 2 ** -(k + 52))
        # choose q so that 10^(P-1) * 10^q <= value < 10^P * 10^q
        q = len(str(int(lo))) - P if lo >= 1 else -len(str(int(1 / lo))) - P
        for qq in (q - 1, q, q + 1):
            r = (F(10) ** qq if qq >= 0 else F(1, 10 ** -qq)) / (F(2) ** (k + 1) if k + 1 >= 0 else F(1, 2 ** -(k + 1)))
            found = 0
            prev = None
            for c, ai, (hp, kp) in convergents(r):
                # semiconvergents between previous and this convergent
                cands = [c]
                if prev is not None:
                    for t in range(1, min(ai, 50)):
                        cands.append(F(prev[0] + t * c.numerator, prev[1] + t * c.denominator))
                prev = (hp, kp)
                for cc in cands:
                    m, d = cc.numerator, cc.denominator
                    for mult in range(1, 40):
                        mm, dd = m * mult, d * mult
                        if dd % 2 == 0 or not (2 ** 52 <= mm < 2 ** 53):
                            continue
                        n = (dd - 1) // 2
                        if not (10 ** (P - 1) <= n < 10 ** P):
                            continue
                        v = F(mm) * (F(2) ** k if k >= 0 else F(1, 2 ** -k))
                        x = float(v)
                        if F(x) != v:
                            continue
                        out.append((x, P))
                        found += 1
                if c.denominator > 10 ** (P + 2) or found >= maxper:
                    break
    seen = set()
    res = []
    for x, P in out:
        if x in seen:
            continue
        seen.add(x)
        res.append('fmt %r %%.%de' % (x, P - 1))
        res.append('fmt %r %%.%dg' % (x, P))
    return res


if __name__ == '__main__':
    print('\n'.join(lines(int(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]),
                          int(sys.argv[4]) if len(sys.argv) > 4 else 3)))
