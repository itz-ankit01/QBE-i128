#include <stdio.h>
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
extern u128 accum(u128,int);
extern u128 sel(int,u128,u128);
extern u128 omov(u128);
int main(void){
	{ int ns[]={0,1,2,5,17}; for(int i=0;i<NV;i++)for(int k=0;k<5;k++)
		pr("accum", accum(V[i], ns[k])); }
	for(int i=0;i<NV;i++)for(int j=0;j<NV;j++){
		pr("sel0", sel(0, V[i], V[j]));
		pr("sel1", sel(1, V[i], V[j]));
		pr("mov", omov(V[i]));
	}
	return 0;
}
