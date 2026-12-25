// Places the parts of a small redstone circuit and joins them with dust, by simulated annealing.
// The circuit may repeat along x with period P, so that one bit slice can be packed against its
// own neighbours. Usage: place SPEC SEED SECONDS; see spec.py for SPEC.
// Further arguments: starting temperature, earlier layout to go on from.
#include <algorithm>
#include <array>
#include <chrono>
#include <cmath>
#include <cstring>
#include <fstream>
#include <iostream>
#include <map>
#include <random>
#include <sstream>
#include <vector>
using namespace std;

struct V { int x, y, z; };
V operator+(V a, V b) { return {a.x + b.x, a.y + b.y, a.z + b.z}; }
V operator-(V a, V b) { return {a.x - b.x, a.y - b.y, a.z - b.z}; }
bool operator==(V a, V b) { return a.x == b.x && a.y == b.y && a.z == b.z; }
const V D4[4] = {{0, 0, -1}, {1, 0, 0}, {0, 0, 1}, {-1, 0, 0}};  // north east south west
const char *DN[4] = {"north", "east", "south", "west"};
const V UP{0, 1, 0};

enum { NONE, DUST, TORCH, DIODE };
struct Cell {
    uint8_t type = 0, dir = 0, part = 0;  // part 1: the side repeater of a two-diode part
    int8_t solid = 0, air = 0, sens = 0;  // sens: a block whose power is read, for net (sn, si)
    int16_t net = -1, inst = 0, sn = -1, si = 0;
};
struct Ref { int net = -1, off = 0, lim = -1; };  // lim: most dust between source and here
struct Net { string name; bool global = false, row = false, refresh = false; int y = 1, z = 1; };
enum { WALL, REP, CMP, INPORT, OUTPORT };
struct Comp {
    string name; int kind; Ref in, side; vector<Ref> outs; bool amp = false;
    V p{1, 1, 1}; int dir = 0, mode = 0, sdir = 0, smode = 0;  // mode 1: read through a block
    bool placed = false;
    vector<int> xs;  // allowed x for ports
    int face = -1; bool fixed = false;
};
struct Pin { Ref r; vector<V> c; int role; bool fixed = false; };  // role 0 source, 1 sink, 2 sink that must stay strong
struct Op { V p; int k; };                      // k: 0 dust, 1 solid, 2 air

int P, H, Z, wrapx, tight;
const int ENTRY = 7;  // most dust from a new part to finished wiring
vector<Net> nets; vector<Comp> comps;
vector<vector<V>> fixedDust;  // finished wiring around the box, by net
int X0 = 1, X1 = 0;           // x range for new parts
mt19937 rng;
int rnd(int n) { return rng() % n; }
int fdiv(int a, int b) { return a >= 0 ? a / b : -((-a + b - 1) / b); }

struct State {
    vector<Cell> g; vector<Comp> c; vector<Net> n;
    vector<vector<Op>> ops; vector<int> miss, len, pen;
} S;

int KT[4096], MT[4096];  // tables, because these divisions are the innermost operation
void tables() { for (int i = 0; i < 4096; i++) { int x = i - 2048; KT[i] = wrapx ? fdiv(x, P) : 0; MT[i] = x - KT[i] * P; } }
int K(int x) { return KT[x + 2048]; }
bool inside(V p) { return p.y >= 0 && p.y < H && p.z >= 0 && p.z < Z && (wrapx || (p.x >= 0 && p.x < P)); }
Cell &at(V p) { return S.g[(p.y * Z + p.z) * P + MT[p.x + 2048]]; }
bool same(int an, int ai, int bn, int bi) { return an == bn && (nets[an].global || ai == bi); }
bool isnet(const Cell &c, V p, Ref r, int inst) { return same(c.net, c.inst + K(p.x), r.net, r.off + inst); }

// May a dust of net (n, i) at p lie next to the part in cell c at q?
bool friendly(const Cell &c, V q, V p, int n, int i) {
    const Comp &m = S.c[c.net]; int ci = c.inst + K(q.x);
    if (c.type == TORCH) {
        for (auto &o : m.outs) if (same(o.net, o.off + ci, n, i)) return true;
        return false;
    }
    V d = D4[c.dir]; Ref in = c.part ? m.side : m.in;
    if (p == q + d) return !c.part && !m.outs.empty() && same(m.outs[0].net, m.outs[0].off + ci, n, i);
    if (p == q - d) return in.net >= 0 && same(in.net, in.off + ci, n, i);
    if (m.kind == CMP && !c.part) return same(m.side.net, m.side.off + ci, n, i);
    return true;
}

bool okDust(int n, V p, vector<V> *caps) {
    if (p.y < 1 || p.y >= H || p.z < 1 || p.z > Z - 2 || (!wrapx && (p.x < 1 || p.x > P - 2))) return false;
    Cell &c = at(p);
    if (c.type == DUST && isnet(c, p, {n, 0}, 0)) return true;
    if (c.type || c.solid) return false;
    Cell &s = at(p - UP);
    if (s.type || s.air || (s.sens && !same(s.sn, s.si + K(p.x), n, 0))) return false;
    if (p.y + 1 < H) { Cell &u = at(p + UP); if (u.type == TORCH && !friendly(u, p + UP, p, n, 0)) return false; }
    for (auto d : D4) {
        V q = p + d;
        if (!inside(q)) continue;
        Cell &m = at(q);
        if (m.type == DUST && !isnet(m, q, {n, 0}, 0)) return false;
        if (m.type > DUST && !friendly(m, q, p, n, 0)) return false;
        if (m.sens && !same(m.sn, m.si + K(q.x), n, 0)) return false;
        if (p.y + 1 < H) {
            Cell &u = at(q + UP);
            if (u.type == DUST && !isnet(u, q, {n, 0}, 0)) {
                Cell &l = at(p + UP);
                if (l.type || l.air) return false;
                if (caps) caps->push_back(p + UP);
            }
        }
        Cell &l = at(q - UP);
        if (l.type == DUST && !isnet(l, q, {n, 0}, 0)) {
            if (m.type || m.air) return false;
            if (caps) caps->push_back(q);
        }
    }
    return true;
}

void apply(int n, const Op &o, int s) {
    Cell &c = at(o.p);
    if (o.k == 0) { c.type = s > 0 ? DUST : NONE; c.net = s > 0 ? n : -1; c.inst = nets[n].global ? 0 : -K(o.p.x); }
    else if (o.k == 1) c.solid += s; else c.air += s;
}
void undo(int n, size_t to) {
    auto &v = S.ops[n];
    while (v.size() > to) { apply(n, v.back(), -1); v.pop_back(); }
}
void rip(int n) { undo(n, 0); }

bool addDust(int n, V p) {
    vector<V> caps;
    if (!okDust(n, p, &caps)) return false;
    if (at(p).type == DUST) return true;
    auto put = [&](V q, int k) { S.ops[n].push_back({q, k}); apply(n, S.ops[n].back(), 1); };
    put(p, 0); put(p - UP, 1);
    for (V q : caps) put(q, 1);
    return true;
}

vector<Pin> compPins(const Comp &m) {
    vector<Pin> out; V d = D4[m.dir];
    if (m.kind == WALL) {
        for (auto &o : m.outs) {
            Pin q{o, {}, 0};
            for (auto e : D4) if (!(e == V{-d.x, 0, -d.z})) q.c.push_back(m.p + e);
            q.c.push_back(m.p - UP); out.push_back(q);
        }
        out.push_back({m.in, {m.p - d + UP}, 1});
        return out;
    }
    if (m.kind != OUTPORT) out.push_back({m.outs[0], {m.p + d}, 0});
    if (m.kind != INPORT) out.push_back({m.in, {m.mode ? m.p - d + UP : m.p - d}, 1});
    if (m.side.net >= 0) {
        V e = D4[m.sdir];  // travel direction of the side input
        if (m.amp) { V s = m.p - e; out.push_back({m.side, {m.smode ? s - e + UP : s - e}, 1}); }
        else out.push_back({m.side, {m.p - e, m.p + e}, 2});
    }
    return out;
}

// Puts a part in (or takes it out). On a clash with wiring returns the nets to rip up in `bad`;
// a clash with another part or the box gives false.
bool doComp(int ci, int s, vector<int> *bad) {
    Comp &m = S.c[ci];
    vector<Op> want; vector<pair<V, Ref>> sens; bool ok = true;
    struct Body { V p; int type, dir, part; }; vector<Body> bodies;
    V d = D4[m.dir];
    auto diode = [&](V p, int dir, int part, Ref in, int mode, bool front, bool rear) {
        bodies.push_back({p, DIODE, dir, part}); want.push_back({p - UP, 1});
        if (front) want.push_back({p + D4[dir], 2});
        if (rear) {
            if (mode) { want.push_back({p - D4[dir], 1}); sens.push_back({p - D4[dir], in}); }
            else want.push_back({p - D4[dir], 2});
        }
    };
    if (m.kind == WALL) {
        bodies.push_back({m.p, TORCH, m.dir, 0}); want.push_back({m.p + UP, 2});
        want.push_back({m.p - d, 1}); sens.push_back({m.p - d, m.in});
    } else {
        diode(m.p, m.dir, 0, m.in, m.mode, m.kind != OUTPORT, m.kind != INPORT);
        if (m.amp) diode(m.p - D4[m.sdir], m.sdir, 1, m.side, m.smode, false, true);
    }
    if (s > 0 && !m.fixed) {
        auto clash = [&](V p, int kind) {  // nets whose wiring stands in the way at p
            bool any = false;
            for (size_t n = 0; n < nets.size(); n++) for (auto &o : S.ops[n]) if (o.k == kind) {
                V q = o.p; if (q.y != p.y || q.z != p.z) continue;
                if (wrapx ? (q.x - p.x) % P : q.x != p.x) continue;
                bad->push_back(n); any = true; break;
            }
            return any;
        };
        bool port = m.kind == INPORT || m.kind == OUTPORT;
        auto box = [&](V p) {
            return p.y >= 0 && p.y < H && (wrapx || (p.x >= X0 && p.x <= X1)) && (port || (p.z >= 1 && p.z <= Z - 2));
        };
        for (auto &b : bodies) {
            if (!box(b.p) || b.p.y < 1) return false;
            Cell &c = at(b.p);
            if (c.type > DUST) return false;
            if (c.type == DUST) { bad->push_back(c.net); ok = false; }
            else if (c.solid) { clash(b.p, 1); ok = false; }
        }
        for (auto &o : want) {
            if (o.p.y >= H && o.k == 2) continue;
            if (!box(o.p)) return false;
            Cell &c = at(o.p);
            if (o.k == 1) {
                if (c.type > DUST) return false;
                if (c.type == DUST) { bad->push_back(c.net); ok = false; }
                if (c.air) { clash(o.p, 2); ok = false; }
            } else if (c.solid) { clash(o.p, 1); ok = false; }
        }
        for (auto &q : sens) {
            if (q.first.y + 1 >= H) return false;
            Cell &c = at(q.first);
            if (c.sens && !same(c.sn, c.si + K(q.first.x), q.second.net, q.second.off)) return false;
            for (V e : {D4[0], D4[1], D4[2], D4[3], UP}) {
                V w = q.first + e; if (!inside(w)) continue; Cell &u = at(w);
                if (u.type == DUST && !isnet(u, w, q.second, 0)) { bad->push_back(u.net); ok = false; }
            }
        }
        if (!ok) return !bad->empty();  // blocked by another part's block: not placeable
    }
    for (auto &o : want) { if (o.p.y >= H) continue; Cell &c = at(o.p); (o.k == 1 ? c.solid : c.air) += s; }
    for (auto &q : sens) {
        Cell &c = at(q.first); c.sens += s;
        if (s > 0) { c.sn = q.second.net; c.si = nets[c.sn].global ? 0 : q.second.off - K(q.first.x); }
    }
    for (auto &b : bodies) {
        Cell &c = at(b.p); c = s > 0 ? c : c;
        c.type = s > 0 ? b.type : NONE; c.dir = b.dir; c.part = b.part;
        c.net = s > 0 ? ci : -1; c.inst = -K(b.p.x);
    }
    if (s > 0 && !m.fixed) {  // the part against itself and its neighbours, and dust that now touches it
        for (auto &o : want) if (o.p.y < H) { Cell &c = at(o.p); if ((c.solid && (c.air || c.type)) ) ok = false; }
        for (auto &b : bodies) { Cell &c = at(b.p); if (c.solid) ok = false; }
        for (auto &b : bodies) for (V e : {D4[0], D4[1], D4[2], D4[3], V{0, -1, 0}}) {
            V w = b.p + e; if (!inside(w)) continue; Cell &u = at(w);
            if (u.type != DUST || (e.y && b.type != TORCH)) continue;
            if (!friendly(at(b.p), b.p, w, u.net, u.inst + K(w.x))) { bad->push_back(u.net); ok = false; }
        }
        if (!ok) { doComp(ci, -1, nullptr); return !bad->empty(); }
    }
    m.placed = s > 0;
    return true;
}
// Rips wiring as needed. False if other parts block the place.
bool place(int ci, vector<char> &dirty) {
    for (int t = 0; t < 40; t++) {
        vector<int> bad;
        if (!doComp(ci, 1, &bad)) return false;
        if (S.c[ci].placed) return true;
        for (int n : bad) if (!S.ops[n].empty()) { rip(n); dirty[n] = 1; }
    }
    return false;
}

vector<int> dist_, from_; vector<char> okc;
struct Way { int to, lid; };           // lid: cell that must stay open, or -1
struct Spot { V p; Way w[12]; };       // to = -1: outside
vector<Spot> spots;
void buildSpots() {
    int W = wrapx ? 3 * P : P, off = wrapx ? P : 0;
    spots.resize(W * H * Z);
    for (int i = 0; i < W * H * Z; i++) {
        V p{i % W - off, i / W / Z, i / W % Z}; spots[i].p = p;
        for (int k = 0; k < 4; k++) for (int j = 0; j < 3; j++) {
            int dy = j == 2 ? -1 : j; V w = p + D4[k]; w.y += dy; Way &o = spots[i].w[3 * k + j]; o = {-1, -1};
            if (w.x < -off || w.x >= W - off || w.y < 1 || w.y >= H || w.z < 1 || w.z > Z - 2 || p.y + (dy == 1) >= H) continue;
            o.to = (w.y * Z + w.z) * W + w.x + off;
            if (dy) { V l = (dy == 1 ? p : w) + UP; o.lid = l.y < H ? (l.y * Z + l.z) * P + MT[l.x + 2048] : -1; }
        }
    }
}
vector<vector<int>> partsOf;  // by net
void route(int n) {
    rip(n);
    vector<Pin> pins;
    for (int ci : partsOf[n]) if (S.c[ci].placed) for (auto &q : compPins(S.c[ci])) if (q.r.net == n) {
        for (V &c : q.c) c.x -= nets[n].global ? 0 : q.r.off * P;
        q.fixed = S.c[ci].fixed;
        if (q.fixed && !wrapx && none_of(q.c.begin(), q.c.end(), inside)) continue;  // cut off with the rest of its slice
        pins.push_back(q);
    }
    S.miss[n] = 0; S.pen[n] = 0;
    vector<V> tree = fixedDust[n];
    if (nets[n].row && tree.empty()) {
        for (int x = wrapx ? 0 : 1; x < (wrapx ? P : P - 1); x++) {
            V p{x, S.n[n].y, S.n[n].z};
            if (!addDust(n, p)) { rip(n); S.miss[n] = pins.size() + 1; S.len[n] = 0; return; }
            tree.push_back(p);
        }
    }
    int W = wrapx ? 3 * P : P, off = wrapx ? P : 0, N = W * H * Z;
    auto id = [&](V p) { return ((p.y * Z) + p.z) * W + p.x + off; };
    auto pos = [&](int i) { return spots[i].p; };
    auto met = [&](const Pin &q) {
        for (V c : q.c) if (inside(c)) { Cell &t = at(c); if (t.type == DUST && isnet(t, c, {n, 0}, 0)) return true; }
        return false;
    };
    shuffle(pins.begin(), pins.end(), rng);
    vector<char> done(pins.size(), 0);
    int fails = 0; vector<int> banned; static vector<int> q, goal;
    dist_.assign(N, -1); from_.assign(N, -1); okc.assign(N, 2); goal.assign(N, -1);
    bool fresh = true; size_t seen = 0; int lastfails = 0;
    while (true) {
        bool all = true;
        for (size_t i = 0; i < pins.size(); i++) if (!done[i]) { if (met(pins[i])) done[i] = 1; else all = false; }
        if (all) break;
        size_t start = pins.size(); bool any = false;
        if (!fresh) {
            for (int i : q) dist_[i] = -1;
            fill(goal.begin(), goal.end(), -1);
            for (size_t t = seen; t < tree.size(); t++)  // only cells near the new dust can have changed
                for (int k = wrapx ? -2 * P : 0; k <= (wrapx ? 2 * P : 0); k += P) {
                    int x0 = tree[t].x + k;
                    if (x0 < -off - 2 || x0 >= W - off + 2) continue;
                    for (int y = -3; y < 3; y++) for (int z = -2; z < 3; z++) for (int x = abs(z) - 2; x <= 2 - abs(z); x++) {
                        V w{x0 + x, tree[t].y + y, tree[t].z + z};
                        if (w.x >= -off && w.x < W - off && w.y >= 0 && w.y < H && w.z >= 0 && w.z < Z) okc[id(w)] = 2;
                    }
                }
        }
        seen = tree.size();
        fresh = false; q.clear();
        vector<V> src = tree;
        if (tree.empty()) {
            for (start = 0; done[start]; start++);
            src = pins[start].c;
        }
        for (size_t i = 0; i < pins.size(); i++) if (!done[i] && i != start)
            for (V c : pins[i].c) if (inside(c) && c.x >= -off && c.x < W - off) { goal[id(c)] = i; any = true; }
        if (nets[n].global && wrapx) for (size_t i = 0; i < pins.size(); i++) if (!done[i] && i != start)
            for (V c : pins[i].c) if (inside(c)) for (int k = -1; k < 2; k++) goal[id({c.x - K(c.x) * P + k * P, c.y, c.z})] = i;
        int hit = -1; for (int i : banned) okc[i] = 0;
        if (!banned.empty() && fails != lastfails) { fill(okc.begin(), okc.end(), 2); for (int i : banned) okc[i] = 0; lastfails = fails; }
        auto legal = [&](V p) {
            int i = id(p); if (okc[i] == 2) okc[i] = okDust(n, p, nullptr); return okc[i];
        };
        for (V p : src) if (inside(p) && p.x >= -off && p.x < W - off && (!tree.empty() || legal(p)) && dist_[id(p)] < 0) { dist_[id(p)] = 0; from_[id(p)] = -1; q.push_back(id(p)); }
        if (tree.empty() && q.empty()) { S.miss[n] += 1; done[start] = 1; continue; }
        if (!tree.empty()) {   // ends that are walled in: found out from their side, that is cheap
            size_t alive = 0;
            for (size_t i = 0; i < pins.size(); i++) if (!done[i]) {
                int ball[16], cnt = 0; bool open = false;
                auto add = [&](int j) {
                    if (dist_[j] == 0) { open = true; return; }
                    for (int k = 0; k < cnt; k++) if (ball[k] == j) return;
                    if (okc[j] == 0 || (okc[j] == 2 && !legal(spots[j].p))) return;
                    ball[cnt++] = j; if (cnt >= 14) open = true;
                };
                for (V c : pins[i].c) if (inside(c) && c.x >= -off && c.x < W - off && !open) add(id(c));
                for (int h = 0; h < cnt && !open; h++) for (auto &o : spots[ball[h]].w)
                    if (o.to >= 0 && !open && (o.lid < 0 || !S.g[o.lid].solid)) add(o.to);
                if (open) alive++;
                else for (V c : pins[i].c) if (inside(c) && c.x >= -off && c.x < W - off) goal[id(c)] = -1;
            }
            if (!alive) q.clear();
        }
        int xl = 99999, xh = -99999, zl = 99999, zh = -99999;  // stay near the box around all ends
        auto grow = [&](V p) { xl = min(xl, p.x - 3); xh = max(xh, p.x + 3); zl = min(zl, p.z - 3); zh = max(zh, p.z + 3); };
        if (!nets[n].row) { for (V p : src) grow(p); for (size_t i = 0; i < pins.size(); i++) if (!done[i]) for (V c : pins[i].c) grow(c); }
        else { for (size_t i = 0; i < pins.size(); i++) if (!done[i]) for (V c : pins[i].c) { grow(c); } zl = min(zl, tree[0].z - 3); zh = max(zh, tree[0].z + 3); if (wrapx) { xl -= P; xh += P; } else { xl = 0; xh = P; } }
        for (size_t h = 0; h < q.size() && hit < 0; h++) {
            int at_ = q[h];
            if (goal[at_] >= 0) { hit = at_; break; }
            int r = rng() & 3;
            for (int k = 0; k < 4; k++) for (int j = 0; j < 3; j++) {
                const Way &o = spots[at_].w[3 * ((k + r) & 3) + j];
                if (o.to < 0 || dist_[o.to] >= 0 || okc[o.to] == 0) continue;
                if (o.lid >= 0 && S.g[o.lid].solid) continue;
                V to = spots[o.to].p;
                if (to.x < xl || to.x > xh || to.z < zl || to.z > zh) continue;
                if (okc[o.to] == 2 && !legal(spots[o.to].p)) continue;
                dist_[o.to] = dist_[at_] + 1; from_[o.to] = at_; q.push_back(o.to);
            }
        }
        if (hit < 0) {
            if (tree.empty()) { S.miss[n]++; done[start] = 1; if (!any) break; continue; }
            for (size_t i = 0; i < pins.size(); i++) if (!done[i]) {
                S.miss[n]++; done[i] = 1; int near = 10;  // the nearer, the better
                for (V a : tree) for (V c : pins[i].c) near = min(near, abs(a.x - c.x) + abs(a.y - c.y) + abs(a.z - c.z));
                S.pen[n] += 2 * near;
            }
            break;
        }
        vector<V> path; for (int i = hit; i >= 0; i = from_[i]) path.push_back(pos(i));
        size_t mark = S.ops[n].size(); int fail = -1;
        for (size_t i = 0; i < path.size(); i++) {
            if (!addDust(n, path[i])) { fail = i; break; }
            if (i && path[i].y != path[i - 1].y) {
                V low = path[i].y < path[i - 1].y ? path[i] : path[i - 1];
                if (at(low + UP).solid) { fail = i; break; }
                S.ops[n].push_back({low + UP, 2}); apply(n, S.ops[n].back(), 1);
            }
        }
        if (fail >= 0) {
            undo(n, mark); banned.push_back(id(path[fail]));
            if (++fails > 4) { for (size_t i = 0; i < pins.size(); i++) if (!done[i]) S.miss[n]++; break; }
            continue;
        }
        for (V p : path) tree.push_back(p);
    }
    // -- length, signal strength, and a place for a repeater that refreshes the signal
    vector<V> cells; for (auto &o : S.ops[n]) if (o.k == 0) cells.push_back(o.p);
    S.len[n] = cells.size();
    if (S.miss[n]) return;
    auto next = [&](V p, auto f) {
        for (auto d : D4) for (int dy : {0, 1, -1}) {
            V w = p + d; w.y += dy;
            if (!inside(w) || w.y < 1 || w.x < -off || w.x >= W - off) continue;
            Cell &t = at(w);
            if (t.type != DUST || !isnet(t, w, {n, 0}, 0)) continue;
            if (dy == 1 && at(p + UP).solid) continue;
            if (dy == -1 && at(w + UP).solid) continue;
            f(w, dy);
        }
    };
    auto flood = [&](const vector<V> &s, int cut) {
        dist_.assign(N, -1); vector<int> q;
        for (V p : s) { int i = id(p); if (i != cut && dist_[i] < 0) { dist_[i] = 0; q.push_back(i); } }
        for (size_t h = 0; h < q.size(); h++) next(pos(q[h]), [&](V w, int) {
            int i = id(w); if (i != cut && dist_[i] < 0) { dist_[i] = dist_[q[h]] + 1; q.push_back(i); } });
    };
    auto touch = [&](const Pin &p) {
        vector<V> r; for (V c : p.c) if (inside(c) && c.x >= -off && c.x < W - off) { Cell &t = at(c); if (t.type == DUST && isnet(t, c, {n, 0}, 0)) r.push_back(c); }
        return r;
    };
    if (!nets[n].row) for (auto &s : pins) if (s.role == 0) {
        flood(touch(s), -1);
        if (!s.fixed && !fixedDust[n].empty()) {  // reach finished wiring while still strong
            int best = 99; for (V c : fixedDust[n]) if (dist_[id(c)] >= 0) best = min(best, dist_[id(c)]);
            S.pen[n] += max(0, best - ENTRY) * 4;
        }
        for (auto &t : pins) if (t.role && !t.fixed) {
            int best = 99; for (V c : touch(t)) if (dist_[id(c)] >= 0) best = min(best, dist_[id(c)]);
            int lim = t.r.lim >= 0 ? t.r.lim : t.role == 2 ? tight : 9;
            if (s.r.lim >= 0) lim = min(lim, s.r.lim);
            S.pen[n] += max(0, best - lim) * 8;
        }
    }
    if (nets[n].row && fixedDust[n].empty()) for (auto &t : pins) if (t.role) {  // taps off a row stay close to it
        flood(vector<V>(tree.begin(), tree.begin() + (wrapx ? P : P - 2)), -1);
        int best = 99; for (V c : touch(t)) if (dist_[id(c)] >= 0) best = min(best, dist_[id(c)]);
        S.pen[n] += max(0, best - 3) * 4;
    }
    if (nets[n].refresh) {
        bool found = false;
        for (V c : cells) {
            int cnt = 0; bool flat = true; V a[12];
            next(c, [&](V w, int dy) { if (dy) flat = false; if (cnt < 12) a[cnt++] = w; });
            if (cnt != 2 || !flat || !(a[0] + a[1] == V{2 * c.x, 2 * c.y, 2 * c.z})) continue;
            bool pin = false;
            for (auto &q : pins) for (V w : touch(q)) if (w.y == c.y && w.z == c.z && (w == c || (nets[n].global && wrapx && (w.x - c.x) % P == 0))) pin = true;
            if (pin) continue;
            if (nets[n].row) { found = true; break; }
            vector<V> s; for (auto &q : pins) if (q.role == 0) for (V w : touch(q)) s.push_back(w);
            flood(s, id(c)); bool reach = false;
            for (auto &q : pins) if (q.role) for (V w : touch(q)) if (dist_[id(w)] >= 0) reach = true;
            if (!reach) { found = true; break; }
        }
        if (!found) S.pen[n] += 40;
    }
}

const double MISS = 80; double miss_cost = MISS;
double cost() {
    double c = 0;
    for (size_t n = 0; n < nets.size(); n++) c += miss_cost * S.miss[n] + S.len[n] + S.pen[n];
    for (auto &m : S.c) if (!m.placed) c += 400;
    return c;
}

void randomise(Comp &m, bool local) {
    if (m.kind == INPORT || m.kind == OUTPORT) {
        int f = m.face >= 0 ? m.face : rnd(2);
        m.p = {m.xs[rnd(m.xs.size())], 1, f ? Z - 1 : 0};
        m.dir = (m.kind == INPORT) != (f == 1) ? 2 : 0;
        return;
    }
    auto coord = [&](V p) { return V{wrapx ? p.x - K(p.x) * P : min(max(p.x, X0), X1), min(max(p.y, 1), H - 1), min(max(p.z, 1), Z - 2)}; };
    if (local) { m.p = coord(m.p + V{rnd(3) - 1, rnd(3) - 1, rnd(3) - 1}); if (rnd(2)) return; }
    else m.p = {wrapx ? rnd(P) : X0 + rnd(X1 - X0 + 1), 1 + rnd(H - 1), 1 + rnd(Z - 2)};
    m.dir = rnd(4); m.mode = rnd(3) == 0; m.smode = rnd(3) == 0; m.sdir = (m.dir + (rnd(2) ? 1 : 3)) & 3;
}

void dump(double c) {
    cout << "cost " << c << "\n";
    int miss = 0; for (size_t n = 0; n < nets.size(); n++) { miss += S.miss[n]; if (S.miss[n] || S.pen[n]) cout << "# " << nets[n].name << " miss " << S.miss[n] << " pen " << S.pen[n] << "\n"; }
    cout << "miss " << miss << "\n";
    for (auto &m : S.c) {
        if (m.fixed) continue;
        if (!m.placed) { cout << "unplaced " << m.name << "\n"; continue; }
        cout << "part " << m.name << " " << m.p.x << " " << m.p.y << " " << m.p.z << " " << DN[m.dir] << " " << m.mode << " " << DN[m.sdir] << " " << m.smode << "\n";
    }
    for (size_t n = 0; n < nets.size(); n++) for (auto &o : S.ops[n]) if (o.k < 2)
        cout << (o.k ? "block " : "dust ") << nets[n].name << " " << o.p.x << " " << o.p.y << " " << o.p.z << "\n";
}

int main(int argc, char **argv) {
    ifstream f(argv[1]); rng.seed(atoi(argv[2])); double secs = atof(argv[3]);
    map<string, int> ni; string line; vector<string> fixes; X1 = -1;
    auto ref = [&](string s) { Ref r; if (s == "-") return r; size_t l = s.find('@'); if (l != string::npos) { r.lim = stoi(s.substr(l + 1)); s = s.substr(0, l); } size_t c = s.find(':'); r.off = c == string::npos ? 0 : stoi(s.substr(c + 1)); r.net = ni.at(s.substr(0, c)); return r; };
    while (getline(f, line)) {
        istringstream s(line); string k; s >> k;
        if (k == "box") s >> P >> H >> Z >> wrapx >> tight;
        else if (k == "net") { Net n; s >> n.name >> n.global >> n.row >> n.refresh; ni[n.name] = nets.size(); nets.push_back(n); }
        else if (k == "part") {
            Comp m; string kind, in, side; s >> m.name >> kind >> in >> side >> m.amp;
            m.kind = kind == "torch" ? WALL : kind == "repeater" ? REP : kind == "comparator" ? CMP : kind == "in" ? INPORT : OUTPORT;
            m.in = ref(in); m.side = ref(side); string t;
            if (m.kind == INPORT || m.kind == OUTPORT) { s >> m.face; }
            while (s >> t) { if (t == "at") { int x; while (s >> x) m.xs.push_back(x); } else m.outs.push_back(ref(t)); }
            comps.push_back(m);
        }
        else if (k == "limit") s >> X0 >> X1;
        else if (k == "fix") fixes.push_back(line);
    }
    tables(); buildSpots();
    S.g.resize(P * H * Z); S.c = comps; S.n = nets;
    S.ops.resize(nets.size()); S.miss.assign(nets.size(), 1); S.len.assign(nets.size(), 0); S.pen.assign(nets.size(), 0);
    partsOf.resize(nets.size());
    for (size_t i = 0; i < comps.size(); i++) {
        auto use = [&](Ref r) { if (r.net >= 0 && (partsOf[r.net].empty() || partsOf[r.net].back() != (int)i)) partsOf[r.net].push_back(i); };
        use(comps[i].in); use(comps[i].side); for (auto &o : comps[i].outs) use(o);
    }
    if (X1 < 0) X1 = P - 2;
    fixedDust.resize(nets.size());
    for (auto &l : fixes) {
        istringstream s(l); string k, w; V p; s >> k >> w;
        if (w == "part") {
            string d, e; s >> w; Comp *m = nullptr; for (auto &c : S.c) if (c.name == w) m = &c;
            s >> m->p.x >> m->p.y >> m->p.z >> d >> m->mode >> e >> m->smode;
            for (int i = 0; i < 4; i++) { if (d == DN[i]) m->dir = i; if (e == DN[i]) m->sdir = i; }
            m->fixed = true; doComp(m - &S.c[0], 1, nullptr); continue;
        }
        string n; if (w == "dust") s >> n;
        s >> p.x >> p.y >> p.z; Cell &c = at(p);
        if (w == "dust") { c.type = DUST; c.net = ni.at(n); c.inst = 0; at(p - UP).solid++; fixedDust[c.net].push_back(p); }
        else if (w == "block") c.solid++; else c.air++;
    }
    vector<char> dirty(nets.size(), 1);
    for (auto &n : S.n) if (n.row && fixedDust[&n - &S.n[0]].empty()) { n.y = 1 + rnd(H - 1); n.z = 1 + rnd(Z - 2); }
    double hot = argc > 4 ? atof(argv[4]) : 20;
    if (argc > 5) {  // go on from an earlier layout, usually with a lower temperature
        ifstream old(argv[5]); map<string, map<pair<int, int>, int>> rows;
        while (getline(old, line)) {
            istringstream s(line); string k, w, d, e; V p; s >> k >> w >> p.x >> p.y >> p.z;
            if (k == "dust" && ni.count(w)) rows[w][{p.y, p.z}]++;
            if (k != "part") continue;
            int mode, smode; s >> d >> mode >> e >> smode;
            for (size_t i = 0; i < comps.size(); i++) if (S.c[i].name == w && !S.c[i].placed) {
                Comp &m = S.c[i]; m.p = p; m.mode = mode; m.smode = smode;
                for (int j = 0; j < 4; j++) { if (d == DN[j]) m.dir = j; if (e == DN[j]) m.sdir = j; }
                place(i, dirty);
            }
        }
        for (auto &r : rows) {
            Net &n = S.n[ni[r.first]]; int most = 0;
            if (n.row) for (auto &q : r.second) if (q.second > most) { most = q.second; n.y = q.first.first; n.z = q.first.second; }
        }
    }
    if (argc > 5) {  // new parts first look for a place that disturbs nothing
        for (size_t n = 0; n < nets.size(); n++) route(n);
        for (size_t i = 0; i < comps.size(); i++) for (int t = 0; t < 3000 && !S.c[i].placed; t++) {
            vector<int> bad; randomise(S.c[i], false); doComp(i, 1, &bad);
        }
    }
    for (size_t i = 0; i < comps.size(); i++) for (int t = 0; t < 2000 && !S.c[i].placed; t++) { randomise(S.c[i], false); place(i, dirty); }
    for (size_t n = 0; n < nets.size(); n++) route(n);
    double cur = cost(), best = cur; State bestS = S;
    auto t0 = chrono::steady_clock::now(); long it = 0; double T = 1, frac = 0;
    while (true) {
        if (it++ % 64 == 0) {
            frac = chrono::duration<double>(chrono::steady_clock::now() - t0).count() / secs;
            if (frac > 1) break;
            T = hot * pow(1.2 / hot, frac);
            miss_cost = 35 + (MISS - 35) * min(1.0, 1.3 * frac); cur = cost();  // loose first, strict later
        }
        static State old; old = S; fill(dirty.begin(), dirty.end(), 0);
        bool ok = true;
        int moves = rnd(6) == 0 ? 2 : 1, first = -1;
        if (rnd(4) == 0) {  // give an unfinished net the way before some others
            vector<int> open; for (size_t n = 0; n < nets.size(); n++) if (S.miss[n] && !nets[n].row) open.push_back(n);
            if (!open.empty()) {
                first = open[rnd(open.size())]; dirty[first] = 1; moves = rnd(3) == 0;
                for (int k = 1 + rnd(5); k--;) { int n = rnd(nets.size()); if (!nets[n].row) dirty[n] = 1; }
            }
        }
        for (int k = 0; k < moves && ok; k++) {
            int i = rnd(S.c.size() + nets.size() / 3);
            if (rnd(3) == 0) {  // a part on a net that is not finished
                vector<int> bad;
                for (size_t j = 0; j < S.c.size(); j++) for (auto &q : compPins(S.c[j])) if (S.miss[q.r.net]) { bad.push_back(j); break; }
                if (!bad.empty()) i = bad[rnd(bad.size())];
            }
            if (i >= (int)S.c.size()) {
                int n = rnd(nets.size());
                if (nets[n].row) { S.n[n].y = min(max(S.n[n].y + rnd(3) - 1, 1), H - 1); S.n[n].z = rnd(4) ? min(max(S.n[n].z + rnd(3) - 1, 1), Z - 2) : 1 + rnd(Z - 2); }
                dirty[n] = 1; continue;
            }
            Comp &m = S.c[i];
            if (m.fixed) { dirty[rnd(nets.size())] = 1; continue; }
            for (auto &q : compPins(m)) if (!dirty[q.r.net]) { dirty[q.r.net] = 1; rip(q.r.net); }
            if (m.placed) doComp(i, -1, nullptr);
            randomise(m, rnd(10) < 7);
            ok = place(i, dirty);
        }
        if (!ok) { swap(S, old); continue; }
        vector<int> todo;
        for (size_t n = 0; n < nets.size(); n++) if (dirty[n] || (S.miss[n] && rnd(3) == 0)) { todo.push_back(n); rip(n); }
        shuffle(todo.begin(), todo.end(), rng);
        stable_sort(todo.begin(), todo.end(), [&](int a, int b) { return nets[a].row + (a == first) > nets[b].row + (b == first); });
        for (int n : todo) S.miss[n] = S.len[n] = S.pen[n] = 0;
        double limit = cur - T * log((1 + rng() % 1000000) / 1e6), c = cost();
        for (int n : todo) if (c <= limit) { route(n); c += miss_cost * S.miss[n] + S.len[n] + S.pen[n]; }
        if (c <= limit) {
            cur = c; for (int m : S.miss) c += (MISS - miss_cost) * m;
            if (c < best) { best = c; bestS = S; }
        } else swap(S, old);
    }
    cerr << it << " moves, best " << best << "\n";
    S = bestS; dump(best);
}
