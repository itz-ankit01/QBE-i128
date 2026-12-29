#include "all.h"

/* Legalization of the 128-bit integer type `o`.
 *
 * The parser marks every `o` temporary with Tmp.iso and emits dedicated
 * opcodes (Oaddo, Omulo, the cXo comparisons, Oloado, ...). This pass runs
 * first in func(), before any other transformation, and rewrites each `o`
 * value into a pair of ordinary 64-bit (Kl) temporaries — a low and a high
 * half — expanding every 128-bit operation into standard multi-precision
 * 64-bit sequences. After this pass no `o` value, opcode, or Tmp.iso flag
 * survives, so SSA construction, register allocation, spilling and emission
 * only ever see ordinary Kw/Kl/Ks/Kd temporaries.
 *
 * Parameters, arguments and returns of type `o` are routed through QBE's
 * existing System V __int128 aggregate ABI (a 16-byte, 16-aligned two-INTEGER
 * -eightbyte object), so register pairing, all-or-nothing stack passing and
 * rax:rdx returns match gcc `__int128` for free. */

typedef struct {
	Ref lo;
	Ref hi;
} Pair;

static Fn *curfn;
static int ntmp0;
static Pair *pairs;
static char *haspair;

static Ins *ob;
static int nob, obcap;

static int
isotmp(Ref r)
{
	return rtype(r) == RTmp && r.val < (uint)ntmp0 && haspair[r.val];
}

static Pair
getpair(Ref r)
{
	assert(isotmp(r));
	return pairs[r.val];
}

static void
put(int op, int k, Ref to, Ref a0, Ref a1)
{
	Ins *n;

	if (nob >= obcap) {
		obcap *= 2;
		n = emalloc(obcap * sizeof(Ins));
		memcpy(n, ob, nob * sizeof(Ins));
		free(ob);
		ob = n;
	}
	ob[nob++] = (Ins){.op = op, .cls = k, .to = to, .arg = {a0, a1}};
}

static Ref
tmp(char *p)
{
	return newtmp(p, Kl, curfn);
}

static Ref
tmpw(char *p)
{
	return newtmp(p, Kw, curfn);
}

static Ref
con(int64_t v)
{
	return getcon(v, curfn);
}

/* --- arithmetic ---------------------------------------------------------- */

static void
add128(Pair d, Pair a, Pair b)
{
	Ref cw, cl, t;

	put(Oadd, Kl, d.lo, a.lo, b.lo);
	cw = tmpw("c");
	put(Ocultl, Kw, cw, d.lo, a.lo); /* carry out of the low limb */
	cl = tmp("c");
	put(Oextuw, Kl, cl, cw, R);
	t = tmp("t");
	put(Oadd, Kl, t, a.hi, b.hi);
	put(Oadd, Kl, d.hi, t, cl);
}

static void
sub128(Pair d, Pair a, Pair b)
{
	Ref bw, bl, t;

	bw = tmpw("b");
	put(Ocultl, Kw, bw, a.lo, b.lo); /* borrow into the high limb */
	put(Osub, Kl, d.lo, a.lo, b.lo);
	bl = tmp("b");
	put(Oextuw, Kl, bl, bw, R);
	t = tmp("t");
	put(Osub, Kl, t, a.hi, b.hi);
	put(Osub, Kl, d.hi, t, bl);
}

static void
mul128(Pair d, Pair a, Pair b)
{
	Ref m32, s32;
	Ref a0, a1, b0, b1, a0b0, a0b0h, a1b0, t, tlo, a0b1, w1, w2;
	Ref a1b1, w1h, hh, uh, cross0, cross1, s1;

	m32 = con(0xffffffff);
	s32 = con(32);
	/* low 64 bits: an ordinary 64-bit truncated product */
	put(Omul, Kl, d.lo, a.lo, b.lo);
	/* umulh(a.lo, b.lo) via 32-bit partial products */
	a0 = tmp("m"); put(Oand, Kl, a0, a.lo, m32);
	a1 = tmp("m"); put(Oshr, Kl, a1, a.lo, s32);
	b0 = tmp("m"); put(Oand, Kl, b0, b.lo, m32);
	b1 = tmp("m"); put(Oshr, Kl, b1, b.lo, s32);
	a0b0 = tmp("m"); put(Omul, Kl, a0b0, a0, b0);
	a0b0h = tmp("m"); put(Oshr, Kl, a0b0h, a0b0, s32);
	a1b0 = tmp("m"); put(Omul, Kl, a1b0, a1, b0);
	t = tmp("m"); put(Oadd, Kl, t, a1b0, a0b0h);
	tlo = tmp("m"); put(Oand, Kl, tlo, t, m32);
	a0b1 = tmp("m"); put(Omul, Kl, a0b1, a0, b1);
	w1 = tmp("m"); put(Oadd, Kl, w1, tlo, a0b1);
	w2 = tmp("m"); put(Oshr, Kl, w2, t, s32);
	a1b1 = tmp("m"); put(Omul, Kl, a1b1, a1, b1);
	w1h = tmp("m"); put(Oshr, Kl, w1h, w1, s32);
	hh = tmp("m"); put(Oadd, Kl, hh, a1b1, w2);
	uh = tmp("m"); put(Oadd, Kl, uh, hh, w1h);
	/* high 64 bits = umulh(lo,lo) + a.lo*b.hi + a.hi*b.lo */
	cross0 = tmp("m"); put(Omul, Kl, cross0, a.lo, b.hi);
	cross1 = tmp("m"); put(Omul, Kl, cross1, a.hi, b.lo);
	s1 = tmp("m"); put(Oadd, Kl, s1, uh, cross0);
	put(Oadd, Kl, d.hi, s1, cross1);
}

static void
bit128(int op, Pair d, Pair a, Pair b)
{
	put(op, Kl, d.lo, a.lo, b.lo);
	put(op, Kl, d.hi, a.hi, b.hi);
}

/* Masks used by the branch-free variable shifts. Returns, via *pmask2 /
 * *pnmask2, the "s>=64" select mask and its complement, and via *pcmask the
 * "s%64 != 0" mask that suppresses the undefined shift-by-64 cross term. Sets
 * *ps1 to s%64. */
static void
shiftmasks(Ref s, Ref *ps1, Ref *pmask2, Ref *pnmask2, Ref *pcmask)
{
	Ref sl, m, m6, nzw, nzl;

	sl = tmp("s"); put(Oextuw, Kl, sl, s, R);
	*ps1 = tmp("s"); put(Oand, Kl, *ps1, sl, con(63));
	m = tmp("s"); put(Oand, Kl, m, sl, con(64));
	m6 = tmp("s"); put(Oshr, Kl, m6, m, con(6));
	*pmask2 = tmp("s"); put(Osub, Kl, *pmask2, con(0), m6);
	*pnmask2 = tmp("s"); put(Oxor, Kl, *pnmask2, *pmask2, con(-1));
	nzw = tmpw("s"); put(Ocnel, Kw, nzw, *ps1, con(0));
	nzl = tmp("s"); put(Oextuw, Kl, nzl, nzw, R);
	*pcmask = tmp("s"); put(Osub, Kl, *pcmask, con(0), nzl);
}

static void
shl128(Pair d, Pair a, Ref s)
{
	Ref s1, mask2, nmask2, cmask;
	Ref tlo, sub, sub63, crs, cross, hs, thi, hi1, hi2;

	shiftmasks(s, &s1, &mask2, &nmask2, &cmask);
	tlo = tmp("h"); put(Oshl, Kl, tlo, a.lo, s1);
	sub = tmp("h"); put(Osub, Kl, sub, con(64), s1);
	sub63 = tmp("h"); put(Oand, Kl, sub63, sub, con(63));
	crs = tmp("h"); put(Oshr, Kl, crs, a.lo, sub63);
	cross = tmp("h"); put(Oand, Kl, cross, crs, cmask);
	hs = tmp("h"); put(Oshl, Kl, hs, a.hi, s1);
	thi = tmp("h"); put(Oor, Kl, thi, hs, cross);
	put(Oand, Kl, d.lo, tlo, nmask2);
	hi1 = tmp("h"); put(Oand, Kl, hi1, thi, nmask2);
	hi2 = tmp("h"); put(Oand, Kl, hi2, tlo, mask2);
	put(Oor, Kl, d.hi, hi1, hi2);
}

static void
shr128(Pair d, Pair a, Ref s)
{
	Ref s1, mask2, nmask2, cmask;
	Ref thi, sub, sub63, crs, cross, ls, tlo, lo1, lo2;

	shiftmasks(s, &s1, &mask2, &nmask2, &cmask);
	thi = tmp("h"); put(Oshr, Kl, thi, a.hi, s1);
	sub = tmp("h"); put(Osub, Kl, sub, con(64), s1);
	sub63 = tmp("h"); put(Oand, Kl, sub63, sub, con(63));
	crs = tmp("h"); put(Oshl, Kl, crs, a.hi, sub63);
	cross = tmp("h"); put(Oand, Kl, cross, crs, cmask);
	ls = tmp("h"); put(Oshr, Kl, ls, a.lo, s1);
	tlo = tmp("h"); put(Oor, Kl, tlo, ls, cross);
	put(Oand, Kl, d.hi, thi, nmask2);
	lo1 = tmp("h"); put(Oand, Kl, lo1, tlo, nmask2);
	lo2 = tmp("h"); put(Oand, Kl, lo2, thi, mask2);
	put(Oor, Kl, d.lo, lo1, lo2);
}

static void
sar128(Pair d, Pair a, Ref s)
{
	Ref s1, mask2, nmask2, cmask;
	Ref sign, thi, sub, sub63, crs, cross, ls, tlo;
	Ref hi1, hi2, lo1, lo2;

	sign = tmp("h"); put(Osar, Kl, sign, a.hi, con(63));
	shiftmasks(s, &s1, &mask2, &nmask2, &cmask);
	thi = tmp("h"); put(Osar, Kl, thi, a.hi, s1);
	sub = tmp("h"); put(Osub, Kl, sub, con(64), s1);
	sub63 = tmp("h"); put(Oand, Kl, sub63, sub, con(63));
	crs = tmp("h"); put(Oshl, Kl, crs, a.hi, sub63);
	cross = tmp("h"); put(Oand, Kl, cross, crs, cmask);
	ls = tmp("h"); put(Oshr, Kl, ls, a.lo, s1);
	tlo = tmp("h"); put(Oor, Kl, tlo, ls, cross);
	hi1 = tmp("h"); put(Oand, Kl, hi1, thi, nmask2);
	hi2 = tmp("h"); put(Oand, Kl, hi2, sign, mask2);
	put(Oor, Kl, d.hi, hi1, hi2);
	lo1 = tmp("h"); put(Oand, Kl, lo1, tlo, nmask2);
	lo2 = tmp("h"); put(Oand, Kl, lo2, thi, mask2);
	put(Oor, Kl, d.lo, lo1, lo2);
}

static void
cmp128(int op, Ref d, Pair a, Pair b)
{
	Ref e, h, l, el;
	int hiop, loop;

	if (op == Oceqo) {
		l = tmpw("c"); put(Oceql, Kw, l, a.lo, b.lo);
		h = tmpw("c"); put(Oceql, Kw, h, a.hi, b.hi);
		put(Oand, Kw, d, l, h);
		return;
	}
	if (op == Ocneo) {
		l = tmpw("c"); put(Ocnel, Kw, l, a.lo, b.lo);
		h = tmpw("c"); put(Ocnel, Kw, h, a.hi, b.hi);
		put(Oor, Kw, d, l, h);
		return;
	}
	switch (op) {
	case Ocslto: hiop = Ocsltl; loop = Ocultl; break;
	case Ocsleo: hiop = Ocsltl; loop = Oculel; break;
	case Ocsgto: hiop = Ocsgtl; loop = Ocugtl; break;
	case Ocsgeo: hiop = Ocsgtl; loop = Ocugel; break;
	case Oculto: hiop = Ocultl; loop = Ocultl; break;
	case Oculeo: hiop = Ocultl; loop = Oculel; break;
	case Ocugto: hiop = Ocugtl; loop = Ocugtl; break;
	case Ocugeo: hiop = Ocugtl; loop = Ocugel; break;
	default: die("unreachable cmp128");
	}
	h = tmpw("c"); put(hiop, Kw, h, a.hi, b.hi);
	e = tmpw("c"); put(Oceql, Kw, e, a.hi, b.hi);
	l = tmpw("c"); put(loop, Kw, l, a.lo, b.lo);
	el = tmpw("c"); put(Oand, Kw, el, e, l);
	put(Oor, Kw, d, h, el);
}

static void
loado(Pair d, Ref p)
{
	Ref t;

	put(Oload, Kl, d.lo, p, R);
	t = tmp("p"); put(Oadd, Kl, t, p, con(8));
	put(Oload, Kl, d.hi, t, R);
}

static void
storeo(Pair a, Ref p)
{
	Ref t;

	put(Ostorel, 0, R, a.lo, p);
	t = tmp("p"); put(Oadd, Kl, t, p, con(8));
	put(Ostorel, 0, R, a.hi, t);
}

/* Expand one instruction; returns 1 if it consumed an `o` operation (and thus
 * emitted its lowering), 0 if the caller should copy it through unchanged. */
static int
expand(Ins *i)
{
	Pair d, a, b;
	Con *c;
	int has_d;

	has_d = rtype(i->to) == RTmp && isotmp(i->to);
	if (has_d)
		d = getpair(i->to);

	switch (i->op) {
	case Oaddo: a = getpair(i->arg[0]); b = getpair(i->arg[1]); add128(d, a, b); return 1;
	case Osubo: a = getpair(i->arg[0]); b = getpair(i->arg[1]); sub128(d, a, b); return 1;
	case Omulo: a = getpair(i->arg[0]); b = getpair(i->arg[1]); mul128(d, a, b); return 1;
	case Oando: a = getpair(i->arg[0]); b = getpair(i->arg[1]); bit128(Oand, d, a, b); return 1;
	case Ooro:  a = getpair(i->arg[0]); b = getpair(i->arg[1]); bit128(Oor, d, a, b); return 1;
	case Oxoro: a = getpair(i->arg[0]); b = getpair(i->arg[1]); bit128(Oxor, d, a, b); return 1;
	case Oshlo: a = getpair(i->arg[0]); shl128(d, a, i->arg[1]); return 1;
	case Oshro: a = getpair(i->arg[0]); shr128(d, a, i->arg[1]); return 1;
	case Osaro: a = getpair(i->arg[0]); sar128(d, a, i->arg[1]); return 1;
	case Oceqo: case Ocneo: case Ocslto: case Ocsleo:
	case Ocsgto: case Ocsgeo: case Oculto: case Oculeo:
	case Ocugto: case Ocugeo:
		a = getpair(i->arg[0]); b = getpair(i->arg[1]);
		cmp128(i->op, i->to, a, b);
		return 1;
	case Oextswo:
		put(Oextsw, Kl, d.lo, i->arg[0], R);
		put(Osar, Kl, d.hi, d.lo, con(63));
		return 1;
	case Oextuwo:
		put(Oextuw, Kl, d.lo, i->arg[0], R);
		put(Ocopy, Kl, d.hi, con(0), R);
		return 1;
	case Oextsl:
		put(Ocopy, Kl, d.lo, i->arg[0], R);
		put(Osar, Kl, d.hi, i->arg[0], con(63));
		return 1;
	case Oextul:
		put(Ocopy, Kl, d.lo, i->arg[0], R);
		put(Ocopy, Kl, d.hi, con(0), R);
		return 1;
	case Oloado:
		loado(d, i->arg[0]);
		return 1;
	case Ostoreo:
		a = getpair(i->arg[0]);
		storeo(a, i->arg[1]);
		return 1;
	case Ocopy:
		if (has_d) {
			if (rtype(i->arg[0]) == RCon) {
				c = &curfn->con[i->arg[0].val];
				put(Ocopy, Kl, d.lo, con(c->bits.i), R);
				put(Ocopy, Kl, d.hi, con(c->wide ? c->hi : 0), R);
			} else {
				a = getpair(i->arg[0]);
				put(Ocopy, Kl, d.lo, a.lo, R);
				put(Ocopy, Kl, d.hi, a.hi, R);
			}
			return 1;
		}
		if (isotmp(i->arg[0])) { /* truncation: o -> w/l */
			a = getpair(i->arg[0]);
			put(Ocopy, i->cls, i->to, a.lo, R);
			return 1;
		}
		return 0;
	default:
		return 0;
	}
}

static void
mtrl(Pair a, Ref *slot)
{
	Ref buf, t;

	buf = tmp("i128b");
	put(Oalloc16, Kl, buf, con(16), R);
	put(Ostorel, 0, R, a.lo, buf);
	t = tmp("i128b");
	put(Oadd, Kl, t, buf, con(8));
	put(Ostorel, 0, R, a.hi, t);
	*slot = buf;
}

static void
legalizeblk(Blk *b)
{
	Phi *p, *pn;
	Pair dp, ap;
	Ins *i, *ie, *a, *j;
	uint n;

	/* split `o` phis into low/high phis */
	for (p=b->phi; p; p=p->link) {
		if (!isotmp(p->to))
			continue;
		dp = getpair(p->to);
		pn = alloc(sizeof *pn);
		*pn = *p; /* copies the fixed arg[]/blk[] arrays and narg */
		pn->to = dp.hi;
		pn->cls = Kl;
		for (n=0; n<p->narg; n++) {
			ap = getpair(p->arg[n]);
			p->arg[n] = ap.lo;
			pn->arg[n] = ap.hi;
		}
		p->to = dp.lo;
		p->cls = Kl;
		pn->link = p->link;
		p->link = pn;
		p = pn;
	}

	obcap = b->nins * 48 + 128;
	nob = 0;
	ob = emalloc(obcap * sizeof(Ins));
	i = b->ins;
	ie = b->ins + b->nins;
	while (i < ie) {
		if (isarg(i->op)) {
			for (j=i; j<ie && isarg(j->op); j++)
				;
			/* materialize `o` arguments before the contiguous arg
			 * group so selcall still sees an uninterrupted run */
			for (a=i; a<j; a++)
				if (a->op == Oargc && rtype(a->arg[0]) == RType
				&& a->arg[0].val == (uint)i128typ
				&& isotmp(a->arg[1])) {
					Ref buf;
					mtrl(getpair(a->arg[1]), &buf);
					a->arg[1] = buf;
				}
			for (a=i; a<j; a++)
				put(a->op, a->cls, a->to, a->arg[0], a->arg[1]);
			i = j;
			continue;
		}
		if (!expand(i))
			put(i->op, i->cls, i->to, i->arg[0], i->arg[1]);
		i++;
	}

	if (b->jmp.type == Jretc && curfn->retty == i128typ
	&& isotmp(b->jmp.arg)) {
		Ref buf;
		mtrl(getpair(b->jmp.arg), &buf);
		b->jmp.arg = buf;
	}

	idup(&b->ins, ob, nob);
	b->nins = nob;
	free(ob);
	ob = 0;
}

void
legalize(Fn *fn)
{
	Blk *b;
	int t, any;
	char nm[NString];

	any = 0;
	for (t=Tmp0; t<fn->ntmp; t++)
		if (fn->tmp[t].iso) {
			any = 1;
			break;
		}
	if (!any && fn->retty != i128typ)
		return;

	curfn = fn;
	ntmp0 = fn->ntmp;
	pairs = emalloc(ntmp0 * sizeof(Pair));
	haspair = emalloc(ntmp0);
	memset(haspair, 0, ntmp0);
	for (t=Tmp0; t<ntmp0; t++)
		if (fn->tmp[t].iso) {
			snprintf(nm, sizeof nm, "%s.lo", fn->tmp[t].name);
			pairs[t].lo = newtmp(nm, Kl, fn);
			snprintf(nm, sizeof nm, "%s.hi", fn->tmp[t].name);
			pairs[t].hi = newtmp(nm, Kl, fn);
			haspair[t] = 1;
		}

	for (b=fn->start; b; b=b->link)
		legalizeblk(b);

	free(pairs);
	free(haspair);
	pairs = 0;
	haspair = 0;
}
