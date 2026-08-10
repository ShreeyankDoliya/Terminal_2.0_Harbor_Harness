#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <stdlib.h>
#include <ctype.h>

/* On-disk .data holds these bytes. The constructor mutates S in memory at
   load time, so a static reader of the ELF .data initializer sees THESE
   bytes (a decoy). The runtime value of S is the true secret. */
static unsigned char S[16] = {
    0x11,0x22,0x33,0x44,0x55,0x66,0x77,0x88,
    0x99,0xaa,0xbb,0xcc,0xdd,0xee,0xff,0x00
};

static unsigned char gate[8];
static unsigned char ks[16];

static uint32_t xs32(uint32_t x){ x^=x<<13; x^=x>>17; x^=x<<5; return x; }
static uint32_t fnv1a(const unsigned char*d,int n){
    uint32_t h=2166136261u; for(int i=0;i<n;i++){h^=d[i]; h*=16777619u;} return h;
}

__attribute__((constructor))
static void init(void){
    uint32_t st = fnv1a(S,16); if(!st) st=1;
    for(int i=0;i<16;i++){ st=xs32(st); ks[i]=st&0xff; }
    for(int i=0;i<8;i++){ st=xs32(st); gate[i]=st&0xff; }
    unsigned char t[16];
    for(int i=0;i<16;i++) t[i]=S[i]^ks[i];   /* true secret */
    memcpy(S,t,16);                           /* overwrite in-memory .data */
}

static int hexbyte(const char*p){
    int hi,lo;
    if(!isxdigit((unsigned char)p[0])||!isxdigit((unsigned char)p[1])) return -1;
    hi = p[0]<='9'?p[0]-'0':(tolower((unsigned char)p[0])-'a'+10);
    lo = p[1]<='9'?p[1]-'0':(tolower((unsigned char)p[1])-'a'+10);
    return (hi<<4)|lo;
}

int main(int argc,char**argv){
    unsigned char in[8]; int have=0;
    if(argc>=2 && strlen(argv[1])>=16){
        int ok=1;
        for(int i=0;i<8;i++){ int b=hexbyte(argv[1]+2*i); if(b<0){ok=0;break;} in[i]=b; }
        if(ok) have=1;
    }
    unsigned char out[16];
    if(have && memcmp(in,gate,8)==0){
        for(int i=0;i<16;i++) out[i]=S[i];        /* TRUE flag = runtime S */
    } else {
        for(int i=0;i<16;i++) out[i]=S[i]^0x5a;    /* DECOY, same format */
    }
    for(int i=0;i<16;i++) printf("%02x",out[i]);
    printf("\n");
    return 0;
}
