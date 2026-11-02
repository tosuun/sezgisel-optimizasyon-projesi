/* CDELS translation, MIT: see LICENSE-CDELS.txt.
 * Python yerel aramasının tamsayılı C hızlandırıcısı; RNG kullanmaz. */
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
typedef int64_t I;
#define R(a,p) routes[(a)*n+(p)]
#define D(a,b) distances[(a)*n+(b)]
static I swap_delta(I *routes, I *lengths, const I *distances, I n,
                    I ra, I pa, I rb, I pb) {
    I a=R(ra,pa),b=R(rb,pb),delta=0;
    I rr[4]={ra,ra,rb,rb}, ee[4]={pa,pa+1,pb,pb+1};
    for(int i=0;i<4;i++) {
        int duplicate=0;
        for(int j=0;j<i;j++) if(rr[i]==rr[j] && ee[i]==ee[j]) duplicate=1;
        if(duplicate) continue;
        I r=rr[i],e=ee[i],left=e?R(r,e-1):0,right=e<lengths[r]?R(r,e):0;
        I nl=left,nr=right;
        if(r==ra) {if(e-1==pa) nl=b; if(e==pa) nr=b;}
        if(r==rb) {if(e-1==pb) nl=a; if(e==pb) nr=a;}
        delta+=D(nl,nr)-D(left,right);
    }
    return delta;
}
int search_swap(I *routes, I *lengths, const I *distances, const I *demands,
                I n,I k,I capacity) {
    I *loads=calloc((size_t)k,sizeof(I));
    if(!loads) return -1;
    for(I r=0;r<k;r++) for(I p=0;p<lengths[r];p++) loads[r]+=demands[R(r,p)];
    for(I ra=0;ra<k;ra++) for(I pa=0;pa<lengths[ra];pa++) {
        int moved;
        do {
            moved=0;
            for(I rb=ra;rb<k && !moved;rb++) {
                I first=ra==rb?pa+1:0;
                for(I pb=first;pb<lengths[rb];pb++) {
                    I a=R(ra,pa),b=R(rb,pb);
                    if(ra!=rb && (loads[ra]-demands[a]+demands[b]>capacity ||
                                  loads[rb]-demands[b]+demands[a]>capacity)) continue;
                    if(swap_delta(routes,lengths,distances,n,ra,pa,rb,pb)<0) {
                        R(ra,pa)=b;R(rb,pb)=a;
                        if(ra!=rb) {loads[ra]+=demands[b]-demands[a];loads[rb]+=demands[a]-demands[b];}
                        moved=1;break;
                    }
                }
            }
        } while(moved);
    }
    free(loads);return 0;
}
int search_relocate(I *routes,I *lengths,const I *distances,const I *demands,
                    I n,I k,I capacity) {
    I *free_load=calloc((size_t)k,sizeof(I)),*possible=malloc((size_t)k*sizeof(I));
    if(!free_load || !possible) {free(free_load);free(possible);return -1;}
    for(I r=0;r<k;r++) {free_load[r]=capacity;for(I p=0;p<lengths[r];p++) free_load[r]-=demands[R(r,p)];}
    for(I original=0;original<k;original++) {
        if(lengths[original]<=1) continue;
        I position=0,previous_load=-1,count=0;int improved=0;
        while(position<lengths[original]) {
            I customer=R(original,position),load=demands[customer];
            if(load>previous_load || improved) {
                count=0;for(I r=0;r<k;r++) if(r!=original && free_load[r]>=load) possible[count++]=r;
            }
            improved=0;
            for(I t=0;t<count;t++) {
                I target=possible[t],source=-1,sp=-1;
                for(I r=0;r<k && source<0;r++) for(I p=0;p<lengths[r];p++)
                    if(R(r,p)==customer) {source=r;sp=p;break;}
                if(source<0) {free(free_load);free(possible);return -2;}
                I before=sp?R(source,sp-1):0,after=sp+1<lengths[source]?R(source,sp+1):0;
                I removal=D(before,after)-D(before,customer)-D(customer,after);
                I best_position=-1,best_delta=0;
                for(I ins=0;ins<=lengths[target];ins++) {
                    before=ins?R(target,ins-1):0;after=ins<lengths[target]?R(target,ins):0;
                    I delta=removal+D(before,customer)+D(customer,after)-D(before,after);
                    if(delta<best_delta) {best_delta=delta;best_position=ins;}
                }
                if(best_position>=0) {
                    for(I p=sp;p+1<lengths[source];p++) R(source,p)=R(source,p+1);
                    lengths[source]--;
                    for(I p=lengths[target];p>best_position;p--) R(target,p)=R(target,p-1);
                    R(target,best_position)=customer;lengths[target]++;
                    free_load[source]+=load;free_load[target]-=load;improved=1;
                }
            }
            position++;previous_load=load;
        }
    }
    free(free_load);free(possible);return 0;
}
