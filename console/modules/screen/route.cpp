// Wires the control logic of the screen: dust and repeaters between fixed blocks.
//
// Negotiated routing: every net takes its best way, ways that would touch each other get more
// expensive round by round, until no two nets touch. A dust next to foreign dust (also one step
// up or down) counts as touching, whichever way the dust would point.
//
// stdin:  X Y Z  rounds
//         one line per occupied cell: "b x y z kind"    kind: s solid, o other
//         "f x y z net"   dust forbidden here for all nets but this one (-1: for all)
//         "n x y z"       no conducting block here
//         "w name weight starts goals" then per start "x y z level", per goal "x y z least level"
//         "e"
// stdout: per net "net i", then "d x y z stone" or "r x y z dir delaybase", or "fail ..."
#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <map>
#include <queue>
#include <set>
#include <string>
#include <vector>
using namespace std;

int X, Y, Z, ROUNDS;
int id(int x, int y, int z) { return (y * Z + z) * X + x; }
struct P { int x, y, z; };
P at(int i) { return {i % X, i / X / Z, i / X % Z}; }
const int DX[4] = {1, -1, 0, 0}, DZ[4] = {0, 0, 1, -1};   // east west south north

struct Node { int cell, level, parent; bool rep; int dir; float cost; bool stone; };
struct Start { int cell, level; };
struct Net {
    string name; float weight; vector<Start> starts; vector<int> goals; map<int, int> least;
    map<int, int> dust;            // cell: level
    set<int> stone;                // dust cells that need a conducting block below
    map<int, int> reps;            // cell: direction
};
const float HURRY = 1.5;            // above 1 the search is faster and the ways a little longer
vector<char> kind, nosolid;
vector<int> owner;                 // 0 free, -1 nobody, n + 1 only net n
vector<int> pressDust, pressRep, stoneBan;
vector<float> history;
vector<Net> nets;
bool blocked = false;

bool inside(int x, int y, int z) { return x >= 1 && x < X - 1 && y >= 1 && y < Y && z >= 1 && z < Z - 1; }

template <class F> void around(int c, F f) {       // cells where foreign dust would touch dust at c
    P p = at(c);
    for (int dy = -1; dy <= 1; dy++) {
        if (p.y + dy < 0 || p.y + dy >= Y) continue;
        f(id(p.x, p.y + dy, p.z));
        for (int d = 0; d < 4; d++) {
            int x = p.x + DX[d], z = p.z + DZ[d];
            if (x >= 0 && x < X && z >= 0 && z < Z) f(id(x, p.y + dy, z));
        }
    }
}
template <class F> void column(int c, F f) {
    P p = at(c);
    for (int dy = -1; dy <= 1; dy++) if (p.y + dy >= 0 && p.y + dy < Y) f(id(p.x, p.y + dy, p.z));
}
void occupy(Net &n, int s) {
    for (auto &[c, l] : n.dust) {
        around(c, [&](int q) { pressDust[q] += s; });
        column(c, [&](int q) { pressRep[q] += s; });
        P p = at(c);
        if (p.y + 2 < Y) stoneBan[id(p.x, p.y + 2, p.z)] += s;      // stone at y + 1 cuts stairs
        if (n.stone.count(c) && p.y >= 2) { pressDust[id(p.x, p.y - 2, p.z)] += s; }
    }
    for (auto &[c, d] : n.reps) column(c, [&](int q) { pressDust[q] += s; pressRep[q] += s; });
}

bool usable(int x, int y, int z, int n) {          // room for dust or a repeater with its floor
    if (!inside(x, y, z)) return false;
    int c = id(x, y, z), b = id(x, y - 1, z);
    return !kind[c] && !kind[b] && (owner[c] == 0 || owner[c] == n + 1);
}

bool route(int ni, float pf) {
    Net &n = nets[ni];
    n.dust.clear(); n.reps.clear(); n.stone.clear();
    set<int> friends;
    for (auto &s : n.starts) { n.dust[s.cell] = s.level; friends.insert(s.cell); }
    vector<int> goals = n.goals;
    P s0 = at(n.starts[0].cell);
    auto dist = [&](int c) { P p = at(c); return abs(p.x - s0.x) + abs(p.y - s0.y) + abs(p.z - s0.z); };
    sort(goals.begin(), goals.end(), [&](int a, int b) { return dist(a) < dist(b); });
    float REP = 4 + 8 * n.weight;
    for (int goal : goals) {
        P gp = at(goal);
        if (n.dust.count(goal)) continue;
        vector<Node> nodes;
        vector<unsigned short> best(X * Y * Z, 0);  // highest level seen at the cell so far + 1
        typedef pair<float, int> Q;
        priority_queue<Q, vector<Q>, greater<Q>> heap;
        auto guess = [&](int c) {
            P p = at(c); int f = abs(p.x - gp.x) + abs(p.z - gp.z), v = abs(p.y - gp.y);
            return (float)max(f, v) * (1 + REP / 16) * HURRY;
        };
        static vector<char> tree;                   // own dust that a new way must not touch
        tree.assign(X * Y * Z, 0);
        for (auto &[c, l] : n.dust) tree[c] = 1;
        for (auto &[c, l] : n.dust) {
            nodes.push_back({c, l, -1, false, -1, 0, false});
            heap.push({guess(c), (int)nodes.size() - 1});
        }
        int end = -1; long steps = 0;
        while (!heap.empty() && steps++ < 3000000) {
            int k = heap.top().second; heap.pop();
            Node a = nodes[k];
            if (best[a.cell] >= a.level + 1) continue;
            best[a.cell] = a.level + 1;
            if (a.cell == goal) { if (a.level >= n.least[goal]) { end = k; break; } continue; }
            P p = at(a.cell);
            int root = k; while (nodes[root].parent >= 0) root = nodes[root].parent;
            auto touches = [&](int c, int from) {   // would dust at c touch this net elsewhere?
                bool bad = false, first = friends.count(nodes[root].cell) && from == nodes[root].cell;
                around(c, [&](int q) {
                    if (q != from && tree[q] && !(first && friends.count(q))) bad = true;
                });
                if (bad) return true;
                P r = at(c);
                for (int j = k; j >= 0; j = nodes[j].parent) {
                    P s = at(nodes[j].cell);
                    if (nodes[j].rep && s.x - DX[nodes[j].dir] == r.x && s.z - DZ[nodes[j].dir] == r.z
                        && abs(s.y - r.y) <= 1) return true;
                    if (nodes[j].cell == from) continue;
                    int f = abs(s.x - r.x) + abs(s.z - r.z), v = abs(s.y - r.y);
                    if (f <= 1 && v <= 1) return true;
                }
                return false;
            };
            auto price = [&](int c, bool rep) {
                float h = history[c];
                return h + pf * (rep ? pressRep[c] : pressDust[c]);
            };
            for (int d = 0; d < 4; d++) {
                int x = p.x + DX[d], z = p.z + DZ[d];
                if (a.level > 1) for (int dy = -1; dy <= 1; dy++) {
                    int y = p.y + dy;
                    if (y < 1 || y >= Y || x < 0 || z < 0 || x >= X || z >= Z) continue;
                    int c = id(x, y, z);
                    if (c != goal && !usable(x, y, z, ni)) continue;
                    if (best[c] >= a.level) continue;
                    if (dy) {                       // the cell above the lower dust must be open
                        P low = dy > 0 ? p : P{x, y, z};
                        if (low.y + 1 >= Y || kind[id(low.x, low.y + 1, low.z)]) continue;
                    }
                    float extra = 0;
                    if (dy) {                       // own stone two levels up cuts this step as well
                        P low = dy > 0 ? p : P{x, y, z};
                        int above = low.y + 2 < Y ? id(low.x, low.y + 2, low.z) : -1;
                        bool cut = above >= 0 && n.stone.count(above);
                        for (int j = k; j >= 0 && !cut; j = nodes[j].parent)
                            cut = nodes[j].stone && nodes[nodes[j].parent].cell == above;
                        if (cut) continue;
                    }
                    if (dy < 0) {                   // the upper one stands on a conductor
                        int b = id(p.x, p.y - 1, p.z);
                        if (nosolid[b] || (kind[b] && kind[b] != 's')) continue;
                        extra = pf * stoneBan[a.cell];
                        // Its stone would cut the steps of own wire two levels below.
                        int under = p.y >= 2 ? id(p.x, p.y - 2, p.z) : -1;
                        bool cuts = under >= 0 && tree[under];
                        for (int j = k; j >= 0 && !cuts; j = nodes[j].parent) cuts = nodes[j].cell == under;
                        if (cuts) continue;
                        if (a.parent < 0 && kind[b] != 's' && !(friends.count(a.cell) == 0)) continue;
                    }
                    if (touches(c, a.cell)) continue;      // at the goal too: a loop with a repeater would hold itself
                    if (c == goal && tree[goal]) continue;
                    float cost = a.cost + 1 + 0.2f * abs(dy) + price(c, false) + extra;
                    nodes.push_back({c, a.level - 1, k, false, d, cost, dy < 0});
                    heap.push({cost + guess(c), (int)nodes.size() - 1});
                }
                int x2 = p.x + 2 * DX[d], z2 = p.z + 2 * DZ[d];
                if (!usable(x, p.y, z, ni) || x2 < 0 || z2 < 0 || x2 >= X || z2 >= Z) continue;
                int r = id(x, p.y, z), c = id(x2, p.y, z2);
                if (r == goal || (c != goal && !usable(x2, p.y, z2, ni)) || best[c] >= 16) continue;
                if (touches(r, a.cell) || touches(c, -1)) continue;
                float cost = a.cost + 2 + REP + price(r, true) + price(c, false);
                nodes.push_back({c, 15, k, true, d, cost, false});
                heap.push({cost + guess(c), (int)nodes.size() - 1});
            }
        }
        if (end < 0) {
            set<int> seen; for (auto &a : nodes) seen.insert(a.cell);
            fprintf(stderr, "no way: %s to %d %d %d (least %d) from %d %d %d, %zu cells reached, %ld steps, best %d\n", n.name.c_str(),
                    gp.x, gp.y, gp.z, n.least[goal], s0.x, s0.y, s0.z, seen.size(), steps, best[goal] - 1);
            blocked = true;
            continue;
        }
        for (int k = end; k >= 0; k = nodes[k].parent) {
            Node &a = nodes[k];
            if (!n.dust.count(a.cell)) n.dust[a.cell] = a.level;
            if (a.parent >= 0) {
                int prev = nodes[a.parent].cell; P p = at(prev);
                if (a.rep) n.reps[id(p.x + DX[a.dir], p.y, p.z + DZ[a.dir])] = a.dir;
                else if (a.stone) n.stone.insert(prev);
            }
        }
    }
    return true;
}

int main() {
    if (scanf("%d %d %d %d", &X, &Y, &Z, &ROUNDS) != 4) return 1;
    int N = X * Y * Z;
    kind.assign(N, 0); nosolid.assign(N, 0); owner.assign(N, 0);
    pressDust.assign(N, 0); pressRep.assign(N, 0); stoneBan.assign(N, 0); history.assign(N, 0);
    char t[8];
    while (scanf("%7s", t) == 1 && t[0] != 'e') {
        int x, y, z;
        if (t[0] == 'w') {
            char name[64]; Net n; int s, g;
            if (scanf("%63s %f %d %d", name, &n.weight, &s, &g) != 4) return 1;
            n.name = name;
            while (s--) { int l; if (scanf("%d %d %d %d", &x, &y, &z, &l) != 4) return 1; n.starts.push_back({id(x, y, z), l}); }
            while (g--) { int l; if (scanf("%d %d %d %d", &x, &y, &z, &l) != 4) return 1; n.goals.push_back(id(x, y, z)); n.least[id(x, y, z)] = l; }
            nets.push_back(n);
            continue;
        }
        if (scanf("%d %d %d", &x, &y, &z) != 3) return 1;
        int c = id(x, y, z);
        if (t[0] == 'b') { char k[4]; if (scanf("%3s", k) != 1) return 1; kind[c] = k[0]; }
        else if (t[0] == 'n') nosolid[c] = 1;
        else if (t[0] == 'f') {
            int n; if (scanf("%d", &n) != 1) return 1;
            int o = n < 0 ? -1 : n + 1;
            owner[c] = owner[c] == 0 || owner[c] == o ? o : -1;
        }
    }
    vector<int> order(nets.size());
    for (size_t i = 0; i < order.size(); i++) order[i] = i;
    stable_sort(order.begin(), order.end(), [&](int a, int b) { return nets[a].weight > nets[b].weight; });
    float pf = 0.5;
    set<int> dirty(order.begin(), order.end());
    for (int round = 0; round < ROUNDS; round++) {
        for (int i : order) {
            if (!dirty.count(i)) continue;
            if (round) occupy(nets[i], -1);
            if (!route(i, pf)) { printf("fail %s\n", nets[i].name.c_str()); return 0; }
            occupy(nets[i], 1);
        }
        if (blocked) { printf("fail blocked\n"); return 0; }
        dirty.clear();
        int clashes = 0; string who;
        for (int i : order) {
            Net &n = nets[i]; occupy(n, -1); bool bad = false;
            for (auto &[c, l] : n.dust) if (pressDust[c] || (n.stone.count(c) && stoneBan[c])) { history[c] += 4; clashes++; bad = true; }
            for (auto &[c, d] : n.reps) if (pressRep[c]) { history[c] += 4; clashes++; bad = true; }
            occupy(n, 1);
            if (bad) { dirty.insert(i); who += n.name + " "; }
        }
        setvbuf(stderr,0,_IOLBF,1000); fprintf(stderr, "round %d clashes %d nets %zu, %.0f s\n", round, clashes, dirty.size(), clock() / 1e6);
        if (dirty.size() && dirty.size() < 9) fprintf(stderr, "   %s\n", who.c_str());
        if (!clashes) {
            for (Net &n : nets) {
                printf("net %s\n", n.name.c_str());
                for (auto &[c, l] : n.dust) { P p = at(c); printf("d %d %d %d %d\n", p.x, p.y, p.z, (int)n.stone.count(c)); }
                for (auto &[c, d] : n.reps) { P p = at(c); printf("r %d %d %d %d\n", p.x, p.y, p.z, d); }
            }
            return 0;
        }
        pf = min(pf * 1.3f, 400.f);
    }
    for (int i : order) {                          // what is left, for the log
        Net &n = nets[i]; occupy(n, -1);
        for (auto &[c, l] : n.dust) if (pressDust[c] || (n.stone.count(c) && stoneBan[c])) {
            P p = at(c); string other;
            for (Net &m : nets) if (&m != &n) {
                bool hit = false;
                for (auto &[q, w] : m.dust) { P r = at(q); if (abs(r.x - p.x) + abs(r.z - p.z) <= 1 && abs(r.y - p.y) <= 2) hit = true; }
                for (auto &[q, w] : m.reps) { P r = at(q); if (r.x == p.x && r.z == p.z && abs(r.y - p.y) <= 1) hit = true; }
                if (hit) other += " " + m.name;
            }
            fprintf(stderr, "clash %s %d %d %d with%s, history %.0f\n", n.name.c_str(), p.x, p.y, p.z, other.c_str(), history[c]);
        }
        occupy(n, 1);
    }
    printf("fail congestion\n");
}
