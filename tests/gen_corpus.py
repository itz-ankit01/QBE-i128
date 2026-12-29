#!/usr/bin/env python3
"""
Hidden-corpus generator for qbe-i128.

For each scenario it writes tests/corpus/<name>/{prog.ssa, driver.c,
expected.txt}. The expected output is computed INDEPENDENTLY of the reference
compiler: a pure-gcc `__int128` reference program (`cref`) is compiled with gcc
and run, and its stdout becomes expected.txt. `driver.c` and `cref` share the
same test vectors and print byte-identical lines, so the QBE-compiled path and
the gcc reference must agree. This guarantees the verifier never trusts the
solution to define correctness.

Every operation in instruction.md is covered: copy of 128-bit constants,
add/sub/mul, and/or/xor, shl/shr/sar across the 64-bit boundary (counts 0, <64,
==64, >64, 127), the full signed/unsigned comparison family (ceqo..cugeo, with
equal-high-limb tie-break cases), extsw/extuw/extsl/extul, w/l truncation,
loado/storeo round-trips, cross-language `__int128` calls in both directions,
16-byte-aligned stack passing of surplus `o` arguments, and heavy register
pressure with many simultaneously-live `o` temporaries.
"""
import os
import subprocess
import tempfile

CORPUS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "corpus")

# Shared C prologue: the test vectors and a printer. driver.c and cref both
# include this verbatim so their inputs and output format are identical.
COMMON = r"""#include <stdio.h>
typedef unsigned __int128 u128;
typedef __int128 s128;

static u128 V[] = {
    (u128)0,
    (u128)1,
    (u128)2,
    (u128)0xFFFFFFFFFFFFFFFFULL,                 /* 2^64 - 1 */
    ((u128)1) << 64,                             /* 2^64 */
    (((u128)1) << 64) + 1,
    (((u128)0x0123456789abcdefULL) << 64) | 0xfedcba9876543210ULL,
    ((u128)0x8000000000000000ULL) << 64,         /* INT128_MIN */
    ~(u128)0,                                    /* -1 / UINT128_MAX */
    (((u128)0x7fffffffffffffffULL) << 64) | 0xffffffffffffffffULL, /* INT128_MAX */
    (((u128)5) << 64) | 7,
    (((u128)5) << 64) | 9,                       /* equal high limb with prev */
    (((u128)0xdeadbeefcafef00dULL) << 64) | 0x0000000000000001ULL,
};
enum { NV = (int)(sizeof(V) / sizeof(V[0])) };

static int SH[] = { 0, 1, 31, 63, 64, 65, 96, 127 };
enum { NSH = (int)(sizeof(SH) / sizeof(SH[0])) };

static void pr(const char *t, u128 x)
{
    printf("%s %llu %llu\n", t,
        (unsigned long long)(x >> 64), (unsigned long long)x);
}
"""


def prog(*funcs):
    return "\n".join(funcs) + "\n"


def driver(externs, body):
    return COMMON + externs + "\nint main(void){\n" + body + "\treturn 0;\n}\n"


def cref(body):
    return COMMON + "\nint main(void){\n" + body + "\treturn 0;\n}\n"


SCENARIOS = {}

# --- add / sub / mul ------------------------------------------------------
SCENARIOS["arith"] = {
    "ssa": prog(
        "export function o $add128(o %a, o %b) {\n@s\n\t%r =o add %a, %b\n\tret %r\n}",
        "export function o $sub128(o %a, o %b) {\n@s\n\t%r =o sub %a, %b\n\tret %r\n}",
        "export function o $mul128(o %a, o %b) {\n@s\n\t%r =o mul %a, %b\n\tret %r\n}",
    ),
    "externs": "extern u128 add128(u128,u128), sub128(u128,u128), mul128(u128,u128);",
    "drv": (
        "\tfor(int i=0;i<NV;i++)for(int j=0;j<NV;j++){\n"
        "\t\tpr(\"add\", add128(V[i],V[j]));\n"
        "\t\tpr(\"sub\", sub128(V[i],V[j]));\n"
        "\t\tpr(\"mul\", mul128(V[i],V[j]));\n\t}\n"
    ),
    "ref": (
        "\tfor(int i=0;i<NV;i++)for(int j=0;j<NV;j++){\n"
        "\t\tpr(\"add\", V[i]+V[j]);\n"
        "\t\tpr(\"sub\", V[i]-V[j]);\n"
        "\t\tpr(\"mul\", V[i]*V[j]);\n\t}\n"
    ),
}

# --- and / or / xor -------------------------------------------------------
SCENARIOS["bitwise"] = {
    "ssa": prog(
        "export function o $and128(o %a, o %b) {\n@s\n\t%r =o and %a, %b\n\tret %r\n}",
        "export function o $or128(o %a, o %b) {\n@s\n\t%r =o or %a, %b\n\tret %r\n}",
        "export function o $xor128(o %a, o %b) {\n@s\n\t%r =o xor %a, %b\n\tret %r\n}",
    ),
    "externs": "extern u128 and128(u128,u128), or128(u128,u128), xor128(u128,u128);",
    "drv": (
        "\tfor(int i=0;i<NV;i++)for(int j=0;j<NV;j++){\n"
        "\t\tpr(\"and\", and128(V[i],V[j]));\n"
        "\t\tpr(\"or\",  or128(V[i],V[j]));\n"
        "\t\tpr(\"xor\", xor128(V[i],V[j]));\n\t}\n"
    ),
    "ref": (
        "\tfor(int i=0;i<NV;i++)for(int j=0;j<NV;j++){\n"
        "\t\tpr(\"and\", V[i]&V[j]);\n"
        "\t\tpr(\"or\",  V[i]|V[j]);\n"
        "\t\tpr(\"xor\", V[i]^V[j]);\n\t}\n"
    ),
}

# --- shl / shr / sar over the full 0..127 shift range ---------------------
SCENARIOS["shifts"] = {
    "ssa": prog(
        "export function o $shl128(o %a, w %s) {\n@s\n\t%r =o shl %a, %s\n\tret %r\n}",
        "export function o $shr128(o %a, w %s) {\n@s\n\t%r =o shr %a, %s\n\tret %r\n}",
        "export function o $sar128(o %a, w %s) {\n@s\n\t%r =o sar %a, %s\n\tret %r\n}",
    ),
    "externs": "extern u128 shl128(u128,int), shr128(u128,int); extern s128 sar128(s128,int);",
    "drv": (
        "\tfor(int i=0;i<NV;i++)for(int k=0;k<NSH;k++){\n"
        "\t\tint s=SH[k];\n"
        "\t\tpr(\"shl\", shl128(V[i],s));\n"
        "\t\tpr(\"shr\", shr128(V[i],s));\n"
        "\t\tpr(\"sar\", (u128)sar128((s128)V[i],s));\n\t}\n"
    ),
    "ref": (
        "\tfor(int i=0;i<NV;i++)for(int k=0;k<NSH;k++){\n"
        "\t\tint s=SH[k];\n"
        "\t\tpr(\"shl\", V[i]<<s);\n"
        "\t\tpr(\"shr\", V[i]>>s);\n"
        "\t\tpr(\"sar\", (u128)(((s128)V[i])>>s));\n\t}\n"
    ),
}

# --- full signed/unsigned comparison family -------------------------------
_CMP = ["ceqo", "cneo", "cslto", "csleo", "csgto", "csgeo",
        "culto", "culeo", "cugto", "cugeo"]
_CMP_SSA = "\n".join(
    "export function w $%s(o %%a, o %%b) {\n@s\n\t%%r =w %s %%a, %%b\n\tret %%r\n}"
    % (nm, nm) for nm in _CMP
)
SCENARIOS["compare"] = {
    "ssa": prog(_CMP_SSA),
    "externs": "".join("extern int %s(u128,u128);\n" % nm for nm in _CMP),
    "drv": (
        "\tfor(int i=0;i<NV;i++)for(int j=0;j<NV;j++)\n"
        "\t\tprintf(\"%d %d %d %d %d %d %d %d %d %d\\n\",\n"
        "\t\t\tceqo(V[i],V[j]),cneo(V[i],V[j]),\n"
        "\t\t\tcslto(V[i],V[j]),csleo(V[i],V[j]),csgto(V[i],V[j]),csgeo(V[i],V[j]),\n"
        "\t\t\tculto(V[i],V[j]),culeo(V[i],V[j]),cugto(V[i],V[j]),cugeo(V[i],V[j]));\n"
    ),
    "ref": (
        "\tfor(int i=0;i<NV;i++)for(int j=0;j<NV;j++){\n"
        "\t\ts128 a=(s128)V[i],b=(s128)V[j]; u128 ua=V[i],ub=V[j];\n"
        "\t\tprintf(\"%d %d %d %d %d %d %d %d %d %d\\n\",\n"
        "\t\t\tua==ub,ua!=ub, a<b,a<=b,a>b,a>=b, ua<ub,ua<=ub,ua>ub,ua>=ub);\n\t}\n"
    ),
}

# --- extensions from w/l --------------------------------------------------
SCENARIOS["extend"] = {
    "ssa": prog(
        "export function o $esw(w %a) {\n@s\n\t%r =o extsw %a\n\tret %r\n}",
        "export function o $euw(w %a) {\n@s\n\t%r =o extuw %a\n\tret %r\n}",
        "export function o $esl(l %a) {\n@s\n\t%r =o extsl %a\n\tret %r\n}",
        "export function o $eul(l %a) {\n@s\n\t%r =o extul %a\n\tret %r\n}",
    ),
    "externs": ("extern u128 esw(int), euw(unsigned);\n"
                "extern u128 esl(long long), eul(unsigned long long);"),
    "drv": (
        "\t{ int ws[]={0,1,-1,2147483647,-2147483648,-123456789};\n"
        "\t  long long ls[]={0,1,-1,9223372036854775807LL,(-9223372036854775807LL-1),-42};\n"
        "\t  for(int i=0;i<6;i++){\n"
        "\t\tpr(\"esw\", esw(ws[i])); pr(\"euw\", euw((unsigned)ws[i]));\n"
        "\t\tpr(\"esl\", esl(ls[i])); pr(\"eul\", eul((unsigned long long)ls[i]));\n\t}}\n"
    ),
    "ref": (
        "\t{ int ws[]={0,1,-1,2147483647,-2147483648,-123456789};\n"
        "\t  long long ls[]={0,1,-1,9223372036854775807LL,(-9223372036854775807LL-1),-42};\n"
        "\t  for(int i=0;i<6;i++){\n"
        "\t\tpr(\"esw\", (u128)(s128)ws[i]); pr(\"euw\", (u128)(unsigned)ws[i]);\n"
        "\t\tpr(\"esl\", (u128)(s128)ls[i]); pr(\"eul\", (u128)(unsigned long long)ls[i]);\n\t}}\n"
    ),
}

# --- truncation to w / l --------------------------------------------------
SCENARIOS["truncate"] = {
    "ssa": prog(
        "export function w $trw(o %a) {\n@s\n\t%r =w copy %a\n\tret %r\n}",
        "export function l $trl(o %a) {\n@s\n\t%r =l copy %a\n\tret %r\n}",
    ),
    "externs": "extern unsigned trw(u128); extern unsigned long long trl(u128);",
    "drv": (
        "\tfor(int i=0;i<NV;i++)\n"
        "\t\tprintf(\"%u %llu\\n\", trw(V[i]), trl(V[i]));\n"
    ),
    "ref": (
        "\tfor(int i=0;i<NV;i++)\n"
        "\t\tprintf(\"%u %llu\\n\",\n"
        "\t\t\t(unsigned)(unsigned int)V[i], (unsigned long long)V[i]);\n"
    ),
}

# --- loado / storeo round-trip through memory -----------------------------
SCENARIOS["memory"] = {
    "ssa": prog(
        "export function $st(o %v, l %p) {\n@s\n\tstoreo %v, %p\n\tret\n}",
        "export function o $ld(l %p) {\n@s\n\t%r =o loado %p\n\tret %r\n}",
    ),
    "externs": "extern void st(u128, void*); extern u128 ld(void*);",
    "drv": (
        "\tfor(int i=0;i<NV;i++){ u128 buf; st(V[i], &buf); pr(\"mem\", ld(&buf)); }\n"
    ),
    "ref": (
        "\tfor(int i=0;i<NV;i++) pr(\"mem\", V[i]);\n"
    ),
}

# --- ABI: surplus `o` args passed 16-byte-aligned on the stack ------------
SCENARIOS["abi_stack"] = {
    "ssa": prog(
        "export function o $many(l %a1, l %a2, l %a3, l %a4, l %a5, l %a6, o %x, o %y) {\n"
        "@s\n"
        "\t%s1 =l add %a1, %a2\n\t%s2 =l add %s1, %a3\n\t%s3 =l add %s2, %a4\n"
        "\t%s4 =l add %s3, %a5\n\t%s5 =l add %s4, %a6\n"
        "\t%e =o extul %s5\n\t%t =o add %x, %y\n\t%r =o add %t, %e\n\tret %r\n}",
    ),
    "externs": "extern u128 many(long,long,long,long,long,long,u128,u128);",
    "drv": (
        "\tfor(int i=0;i<NV;i++)for(int j=0;j<NV;j++)\n"
        "\t\tpr(\"abi\", many(1,2,3,4,5,6,V[i],V[j]));\n"
    ),
    "ref": (
        "\tfor(int i=0;i<NV;i++)for(int j=0;j<NV;j++)\n"
        "\t\tpr(\"abi\", V[i]+V[j]+(u128)(1+2+3+4+5+6));\n"
    ),
}

# --- heavy register pressure: many simultaneously-live `o` temporaries ----
SCENARIOS["regpressure"] = {
    "ssa": prog(
        "export function o $rp(o %a, o %b, o %c, o %d) {\n@s\n"
        "\t%t1 =o add %a, %b\n\t%t2 =o add %c, %d\n"
        "\t%t3 =o mul %a, %c\n\t%t4 =o mul %b, %d\n"
        "\t%t5 =o xor %a, %d\n\t%t6 =o and %b, %c\n"
        "\t%t7 =o add %t1, %t3\n\t%t8 =o add %t2, %t4\n"
        "\t%t9 =o or %t5, %t6\n\t%t10 =o mul %t7, %t8\n"
        "\t%u1 =o add %t10, %t9\n\t%u2 =o sub %u1, %a\n"
        "\t%u3 =o add %u2, %b\n\t%u4 =o xor %u3, %c\n"
        "\t%r =o add %u4, %d\n\tret %r\n}",
    ),
    "externs": "extern u128 rp(u128,u128,u128,u128);",
    "drv": (
        "\tfor(int i=0;i<NV;i++)for(int j=0;j<NV;j++){\n"
        "\t\tu128 a=V[i],b=V[j],c=V[(i+1)%NV],d=V[(j+2)%NV];\n"
        "\t\tpr(\"rp\", rp(a,b,c,d));\n\t}\n"
    ),
    "ref": (
        "\tfor(int i=0;i<NV;i++)for(int j=0;j<NV;j++){\n"
        "\t\tu128 a=V[i],b=V[j],c=V[(i+1)%NV],d=V[(j+2)%NV];\n"
        "\t\tu128 t1=a+b,t2=c+d,t3=a*c,t4=b*d,t5=a^d,t6=b&c;\n"
        "\t\tu128 t7=t1+t3,t8=t2+t4,t9=t5|t6,t10=t7*t8;\n"
        "\t\tu128 u1=t10+t9,u2=u1-a,u3=u2+b,u4=u3^c,r=u4+d;\n"
        "\t\tpr(\"rp\", r);\n\t}\n"
    ),
}

# --- 128-bit constant materialization (copy of >64-bit / negative) --------
SCENARIOS["constants"] = {
    "ssa": prog(
        "export function o $kmax() {\n@s\n"
        "\t%r =o copy 170141183460469231731687303715884105727\n\tret %r\n}",
        "export function o $kbig() {\n@s\n"
        "\t%r =o copy 18446744073709551617\n\tret %r\n}",
        "export function o $kneg() {\n@s\n\t%r =o copy -1\n\tret %r\n}",
        "export function o $ksmall() {\n@s\n\t%r =o copy 42\n\tret %r\n}",
    ),
    "externs": "extern u128 kmax(void), kbig(void), kneg(void), ksmall(void);",
    "drv": (
        "\tpr(\"kmax\", kmax()); pr(\"kbig\", kbig());\n"
        "\tpr(\"kneg\", kneg()); pr(\"ksmall\", ksmall());\n"
    ),
    "ref": (
        "\tpr(\"kmax\", (u128)(((u128)0x7fffffffffffffffULL<<64)|0xffffffffffffffffULL));\n"
        "\tpr(\"kbig\", (u128)((((u128)1)<<64)+1));\n"
        "\tpr(\"kneg\", ~(u128)0);\n"
        "\tpr(\"ksmall\", (u128)42);\n"
    ),
}


# --- control flow: `o` phi nodes, block arguments, loops, plain copy --------
SCENARIOS["control"] = {
    "ssa": prog(
        # loop accumulator: `o` phi across a back-edge (adds %a to itself %n times)
        "export function o $accum(o %a, w %n) {\n"
        "@start\n"
        "\t%z =o copy 0\n"
        "\tjmp @loop\n"
        "@loop\n"
        "\t%acc =o phi @start %z, @body %acc2\n"
        "\t%i =w phi @start 0, @body %i2\n"
        "\t%c =w csltw %i, %n\n"
        "\tjnz %c, @body, @end\n"
        "@body\n"
        "\t%acc2 =o add %acc, %a\n"
        "\t%i2 =w add %i, 1\n"
        "\tjmp @loop\n"
        "@end\n"
        "\tret %acc\n}",
        # conditional select: `o` phi with two predecessors
        "export function o $sel(w %c, o %x, o %y) {\n"
        "@start\n"
        "\tjnz %c, @t, @f\n"
        "@t\n\tjmp @j\n"
        "@f\n\tjmp @j\n"
        "@j\n"
        "\t%r =o phi @t %x, @f %y\n"
        "\tret %r\n}",
        # isolated o -> o copy move
        "export function o $omov(o %a) {\n@s\n\t%r =o copy %a\n\tret %r\n}",
    ),
    "externs": ("extern u128 accum(u128,int);\n"
                "extern u128 sel(int,u128,u128);\n"
                "extern u128 omov(u128);"),
    "drv": (
        "\t{ int ns[]={0,1,2,5,17}; for(int i=0;i<NV;i++)for(int k=0;k<5;k++)\n"
        "\t\tpr(\"accum\", accum(V[i], ns[k])); }\n"
        "\tfor(int i=0;i<NV;i++)for(int j=0;j<NV;j++){\n"
        "\t\tpr(\"sel0\", sel(0, V[i], V[j]));\n"
        "\t\tpr(\"sel1\", sel(1, V[i], V[j]));\n"
        "\t\tpr(\"mov\", omov(V[i]));\n\t}\n"
    ),
    "ref": (
        "\t{ int ns[]={0,1,2,5,17}; for(int i=0;i<NV;i++)for(int k=0;k<5;k++)\n"
        "\t\tpr(\"accum\", V[i]*(u128)(unsigned)ns[k]); }\n"
        "\tfor(int i=0;i<NV;i++)for(int j=0;j<NV;j++){\n"
        "\t\tpr(\"sel0\", V[j]);\n"
        "\t\tpr(\"sel1\", V[i]);\n"
        "\t\tpr(\"mov\", V[i]);\n\t}\n"
    ),
}

# --- cross-language QBE -> C: `o` call arguments and `o` call return --------
SCENARIOS["callc"] = {
    "ssa": prog(
        "export function o $qadd(o %a, o %b) {\n@s\n"
        "\t%r =o call $cadd(o %a, o %b)\n\tret %r\n}",
        "export function o $qmix(o %a, o %b, l %n) {\n@s\n"
        "\t%r =o call $cmix(o %a, l %n, o %b)\n\tret %r\n}",
    ),
    "externs": (
        "u128 cadd(u128 a, u128 b){ return a + b; }\n"
        "u128 cmix(u128 a, long n, u128 b){ return a + b + (u128)n; }\n"
        "extern u128 qadd(u128,u128);\n"
        "extern u128 qmix(u128,u128,long);\n"
    ),
    "drv": (
        "\tfor(int i=0;i<NV;i++)for(int j=0;j<NV;j++){\n"
        "\t\tpr(\"qadd\", qadd(V[i],V[j]));\n"
        "\t\tpr(\"qmix\", qmix(V[i],V[j],7));\n\t}\n"
    ),
    "ref": (
        "\tfor(int i=0;i<NV;i++)for(int j=0;j<NV;j++){\n"
        "\t\tpr(\"qadd\", V[i]+V[j]);\n"
        "\t\tpr(\"qmix\", V[i]+V[j]+(u128)7);\n\t}\n"
    ),
}


def expected_from_cref(src):
    with tempfile.TemporaryDirectory() as d:
        c = os.path.join(d, "ref.c")
        exe = os.path.join(d, "ref")
        with open(c, "w") as f:
            f.write(src)
        subprocess.run(["gcc", "-O2", "-o", exe, c], check=True)
        out = subprocess.run([exe], capture_output=True, text=True, check=True)
        return out.stdout


def main():
    for name, s in SCENARIOS.items():
        d = os.path.join(CORPUS, name)
        os.makedirs(d, exist_ok=True)
        drv = driver(s["externs"], s["drv"])
        ref = cref(s["ref"])
        with open(os.path.join(d, "prog.ssa"), "w") as f:
            f.write(s["ssa"])
        with open(os.path.join(d, "driver.c"), "w") as f:
            f.write(drv)
        with open(os.path.join(d, "expected.txt"), "w") as f:
            f.write(expected_from_cref(ref).strip() + "\n")
        print("generated", name)


if __name__ == "__main__":
    main()
