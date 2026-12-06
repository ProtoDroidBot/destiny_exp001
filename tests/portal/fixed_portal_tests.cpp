#include "FixedPortal.h"
#include <cstdio>
#include <cstring>
#include <cstdlib>
#include <algorithm>

using namespace fixed_portal;
namespace
{
const Pair pair{{0,0,0},{100,50,0},5};
const double inf=std::numeric_limits<double>::infinity(), nan=std::numeric_limits<double>::quiet_NaN();
int checks;
void check(bool v, const char* expr, int line)
{
    ++checks;
    if (!v) { std::fprintf(stderr,"line %d failed: %s\n",line,expr); std::exit(1); }
}
#define CHECK(v) check(static_cast<bool>(v),#v,__LINE__)
bool near(double x,double y,double tol=1e-10) { return std::fabs(x-y)<=tol; }
bool near(Vec3 x,Vec3 y,double tol=1e-10) {return near(x.x,y.x,tol)&&near(x.y,y.y,tol)&&near(x.z,y.z,tol);}
Vec3 add(Vec3 a,Vec3 b){ return {a.x+b.x,a.y+b.y,a.z+b.z}; }
Vec3 scale(Vec3 a,double q){ return {q*a.x,q*a.y,q*a.z}; }
auto line(Vec3 p,Vec3 v){return [=](double t){return Sample{add(p,scale(v,t)),v};};}

void geometry()
{
    CHECK(IsValid(pair));
    for (int entry : {0,1})
    {
        const Vec3 src=entry?pair.b:pair.a, dst=entry?pair.a:pair.b;
        CHECK(near(MapPoint(pair,entry,src),dst));
        for (Vec3 v : {Vec3{1,2,3},{-4,0,9},{0,1,0}})
        {
            CHECK(near(MapVector(v),{-v.x,v.y,-v.z}));
            CHECK(near(MapVector(MapVector(v)),v));
            CHECK(near(MapPoint(pair,entry,add(src,v)), add(dst,MapVector(v))));
            CHECK(near(MapPoint(pair,1-entry,MapPoint(pair,entry,v)),v));
        }
    }
    const Pair large{{1e12,2e12,-1e12},{-1e12,-2e12,1e12},2};
    Hit h{};
    CHECK(FindCrossing(large,.25,1.,line(add(large.a,{.5,.25,3}),{0,0,-7}),h));
    CHECK(near(MapPoint(large,0,h.point),add(large.b,{-.5,.25,0})));
    CHECK(near(h.seconds,3./7.,2e-5)); // float conversion at this origin would lose the whole aperture.
}
void direction()
{
    Hit h{};
    for(int i=0;i!=2;++i)
    {
        const Vec3 c=i?pair.b:pair.a;
        CHECK(FindCrossing(pair,.5,2.,line(add(c,{1,0,10}),{0,0,-10}),h));
        CHECK(h.entrance==i && near(h.seconds,1.) && near(h.point,add(c,{1,0,0})));
        CHECK(!FindCrossing(pair,.5,2.,line(add(c,{0,0,-10}),{0,0,10}),h));
        CHECK(!FindCrossing(pair,.5,2.,line(c,{0,0,-1}),h));
        CHECK(!FindCrossing(pair,.5,2.,line(c,{1,0,0}),h));
        CHECK(FindCrossing(pair,.5,1.,line(add(c,{0,0,3}),{0,0,-3}),h));
        CHECK(near(h.seconds,1.));
        CHECK(!FindCrossing(pair,.5,1.,line(MapPoint(pair,i,h.point),MapVector({0,0,-3})),h));
    }
}
void timing()
{
    Hit h{};
    // Two planes on the same line of flight. The upper one is encountered first.
    const Pair stacked{{0,0,-2},{0,0,5},2};
    auto fly=line({0,0,10},{0,0,-20});
    CHECK(FindCrossing(stacked,1.,1.,fly,h)); CHECK(h.entrance==1 && near(h.seconds,.25));
    for(double t : {0.,.19,.25,std::nextafter(.25,1.)})
    { CHECK(!FindCrossing(stacked,1.,1.,fly,h,t)); }
    CHECK(FindCrossing(stacked,1.,1.,fly,h,.26));
    // A miss at the first aperture does not mask a subsequent eligible aperture.
    const Pair offset{{0,0,-2},{8,0,5},2};
    CHECK(FindCrossing(offset,1.,1.,fly,h)); CHECK(h.entrance==0 && near(h.seconds,.6));
    CHECK(!FindCrossing(offset,1.,1.,fly,h,.4));

    // The center crosses even though the two tick samples are both in front.
    auto trough=[](double t){const double q=t-.5; return Sample{{0,0,16*q*q-1},{0,0,32*q}};};
    CHECK(FindCrossing(pair,1.,1.,trough,h)); CHECK(near(h.seconds,.25));
    // Both samples behind. The ascending passage is ineligible, the descending one is eligible.
    auto peak=[](double t){const double q=t-.5; return Sample{{0,0,1-16*q*q},{0,0,-32*q}};};
    CHECK(FindCrossing(pair,1.,1.,peak,h)); CHECK(near(h.seconds,.75));
}
void clearance()
{
    Hit h{};
    for (double body : {0.,.25,2.,4.75})
    {
        const double limit=pair.radius-body;
        for (double f : {.01,.5,.999999,1.,1.01,2.})
        {
            auto fly=line({f*limit,0,10},{0,0,-1e4});
            CHECK(FindCrossing(pair,body,.003,fly,h)==(f<1.));
            if (f<1.) CHECK(near(h.seconds,.001));
        }
    }
    CHECK(!FindCrossing(pair,1.,1.,line({3,3,1},{0,0,-2}),h));
    CHECK(FindCrossing(pair,1.,1.,line({2.5,2.5,1},{0,0,-2}),h));
    auto tangent=[](double t){const double q=t-.313; return Sample{{0,0,q*q},{0,0,2*q}};};
    CHECK(!FindCrossing(pair,1.,1.,tangent,h));
    auto endTangent=[](double t){const double q=t-1;return Sample{{0,0,q*q},{0,0,2*q}};};
    CHECK(!FindCrossing(pair,1.,1.,endTangent,h));
}

// Independent analytic solution of dv/dt = force - drag*v under constant force.
Sample advance(Sample initial,Vec3 force,double drag,double t)
{
    const double d=-std::expm1(-drag*t), travel=d/drag;
    const Vec3 terminal=scale(force,1./drag), relative=add(initial.velocity,scale(terminal,-1));
    return {add(initial.position,add(scale(terminal,t),scale(relative,travel))),
            add(terminal,scale(relative,1.-d))};
}
void integration()
{
    for (int entry : {0,1})
    for (double drag : {.1,.9,3.})
    for (double tHit : {.02,.37,.98})
    {
        const Vec3 c=entry?pair.b:pair.a;
        const Vec3 force{1.,.5,-8.};
        Sample initial{c,{.75,-.1,-14.}};
        // Set z so the analytic flight reaches the plane at the chosen time.
        initial.position.z += c.z - advance(initial,force,drag,tHit).position.z;
        auto flight=[&](double t){return advance(initial,force,drag,t);};
        Hit h{};
        CHECK(FindCrossing(pair,.2,1.,flight,h)); CHECK(h.entrance==entry && near(h.seconds,tHit));
        const Sample at=flight(h.seconds);
        const Sample out=advance({MapPoint(pair,entry,h.point),MapVector(at.velocity)},MapVector(force),drag,1.-h.seconds);
        const Sample whole=flight(1.);
        CHECK(near(out.position,MapPoint(pair,entry,whole.position)));
        CHECK(near(out.velocity,MapVector(whole.velocity)));
        CHECK(out.velocity.z>0);
        CHECK(!FindCrossing(pair,.2,1.,flight,h,tHit));
    }
}
void invalid()
{
    Hit h{17,9,{3,4,5}};
    auto fly=line({0,0,1},{0,0,-2});
    for (Pair p : {Pair{{0,0,0},{0,0,0},5},{{0,0,0},{8,0,0},5},{{0,0,0},{10,0,0},5},
                              {{0,0,0},{20,0,0},0},{{0,0,0},{20,0,0},-1},{{nan,0,0},{0,0,0},1},
                              {{0,0,0},{0,inf,0},1},{{0,0,0},{0,0,1},inf}})
        { CHECK(!IsValid(p)); CHECK(!FindCrossing(p,0,1.,fly,h)); }
    for (double r : {-1.,5.,6.,inf,nan}) CHECK(!FindCrossing(pair,r,1.,fly,h));
    for (double t : {-1.,0.,inf,nan}) CHECK(!FindCrossing(pair,1.,t,fly,h));
    CHECK(!FindCrossing(pair,0,1.,fly,h,nan));
    CHECK(!FindCrossing(pair,0,1.,[](double t){return Sample{{0,0,1-2*t},{nan,0,-2}};},h));
    CHECK(!FindCrossing(pair,0,1.,[](double t){return Sample{{t==.5?inf:0.,0,1-2*t},{0,0,-2}};},h));
    CHECK(h.entrance==17 && h.seconds==9 && near(h.point,{3,4,5}));
}
}

int main(int argc,char** argv)
{
    struct Group{const char* name;void(*fn)();};
    for(auto group:{Group{"geometry",geometry},{"direction",direction},{"timing",timing},
                    {"clearance",clearance},{"integration",integration},{"invalid",invalid}})
        if(argc==1 || (argc==2 && std::strcmp(argv[1],group.name)==0)) group.fn();
    if (!checks) return 2;
    std::printf("Passed %d checks.\n",checks);
}
