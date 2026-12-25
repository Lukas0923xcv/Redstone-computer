// Places the parts of the clock in a box and joins them with dust, by simulated annealing.
//
//   place X Y Z SEED SECONDS SECONDS_PER_RUN < parts
//
// Input: see describe() in run.py. Output: one line for each better solution, "X Y Z cost",
// then name,x,y,z,orientation for every part, then "| net x,y,z ..." with the wire cells.
//
// Stage 1 moves parts freely; contacts and the estimated wire length cost points. Stage 2
// allows only states without contacts and routes the real wires. A wire stays while it is
// still legal and is routed again when one of its parts moved. The reset part stays in the
// top layer, the stop gate at the bottom.
#include <algorithm>
#include <array>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <iostream>
#include <map>
#include <queue>
#include <random>
#include <string>
#include <vector>
using namespace std;

typedef array<int, 3> Cell;
enum Kind { AIR, SOLID, DUST, DIODE, TORCH };

struct Block { int x, y, z, kind, net, driver; };
struct Shape {                                  // a part in one orientation
    vector<Block> blocks;
    vector<Cell> dustless, open;                // same meaning as in layout.py
    int sx = 0, sz = 0;
    vector<pair<int, vector<Cell>>> pins;       // connected dust pieces with their net
};
struct Part { string name; bool port; vector<Shape> shapes; };
struct Spot { int x, y, z, shape; };
struct State {
    vector<Spot> spots;
    vector<vector<int>> wires;                  // per net
    vector<int> bad_nets;
    int bad = 0;                                // 0 = everything is joined and strong enough
    double cost = 0;
};

vector<Part> parts;
vector<string> nets;
vector<int> order;                              // nets to route; the first SOURCES feed others
const int SOURCES = 5;
int SHORT_PART, SH, NP, HA, Q2, L3O;
int X, Y, Z, TOP;

mt19937_64 rng;
double uniform() { return uniform_real_distribution<>(0, 1)(rng); }
int below(int n) { return rng() % n; }

// -- the grid, with a margin so that neighbours never leave the arrays ------------------------
const int PAD = 3;
int DY, DZ, CELLS, UP, SIDE[4], NEAR[12];
vector<unsigned char> kind, dustless, no_solid, driver, inside;
vector<int> net_at;

int id(int x, int y, int z) { return ((x + PAD) * DY + y + PAD) * DZ + z + PAD; }
Cell cell(int p) { return {p / DZ / DY - PAD, p / DZ % DY - PAD, p % DZ - PAD}; }
bool near_box(int x, int y, int z) {
    return x >= -1 && x <= X && y >= -1 && y <= Y && z >= -1 && z <= Z;
}

void clear_grid() {
    kind.assign(CELLS, AIR);
    dustless.assign(CELLS, 0);
    no_solid.assign(CELLS, 0);
    driver.assign(CELLS, 0);
    net_at.assign(CELLS, -1);
}

// Puts a part on the grid and returns the number of contacts, like Layout.clash.
int stamp(const Part &part, const Spot &s) {
    const Shape &shape = part.shapes[s.shape];
    int edge = part.port ? 0 : 1, contacts = 0;
    for (auto &b : shape.blocks) {
        int x = b.x + s.x, y = b.y + s.y, z = b.z + s.z;
        if (x < edge || x >= X - edge || y < 0 || y >= Y || z < edge || z >= Z - edge) contacts += 3;
        if (!near_box(x, y, z)) continue;
        int p = id(x, y, z);
        if (kind[p] && !(kind[p] == SOLID && b.kind == SOLID && !dustless[p])) contacts++;
        if (b.kind == SOLID) contacts += no_solid[p];
        if (b.kind == DUST) {
            contacts += dustless[p];
            for (int d : NEAR) contacts += kind[p + d] == DUST && net_at[p + d] != b.net;
        }
    }
    auto each = [&](const vector<Cell> &cells, auto f) {
        for (auto &c : cells)
            if (near_box(c[0] + s.x, c[1] + s.y, c[2] + s.z)) f(id(c[0] + s.x, c[1] + s.y, c[2] + s.z));
    };
    each(shape.dustless, [&](int p) { contacts += kind[p] == DUST; });
    each(shape.open, [&](int p) { contacts += kind[p] == SOLID; });
    for (auto &b : shape.blocks) {
        if (!near_box(b.x + s.x, b.y + s.y, b.z + s.z)) continue;
        int p = id(b.x + s.x, b.y + s.y, b.z + s.z);
        kind[p] = b.kind;
        net_at[p] = b.kind == DUST ? b.net : -1;
        driver[p] = b.driver;
    }
    each(shape.dustless, [&](int p) { dustless[p] = 1; });
    each(shape.open, [&](int p) { no_solid[p] = 1; });
    return contacts;
}

// -- wires ------------------------------------------------------------------------------------
bool can_be_dust(int net, int p) {              // like Layout._free
    if (!inside[p] || kind[p] || dustless[p]) return false;
    int floor = p - UP;
    if (kind[floor] == AIR) {
        if (no_solid[floor] || kind[floor - UP] == TORCH) return false;
    } else if (kind[floor] != SOLID) return false;
    for (int d : NEAR)
        if (kind[p + d] == DUST && net_at[p + d] != net) return false;
    return true;
}

void put_dust(int net, int p) {
    kind[p] = DUST;
    net_at[p] = net;
    if (!kind[p - UP]) kind[p - UP] = SOLID;
}

vector<int> reached, seen, steps;               // result of flood()
int flood_id = 0;

void flood(int start) {                         // all dust joined to start, with distances
    reached.assign(1, start);
    seen[start] = ++flood_id;
    steps[start] = 0;
    auto visit = [&](int from, int p) {
        if (seen[p] == flood_id) return;
        seen[p] = flood_id;
        steps[p] = steps[from] + 1;
        reached.push_back(p);
    };
    for (size_t i = 0; i < reached.size(); i++) {
        int p = reached[i];
        for (int d : SIDE) {
            int q = p + d;
            if (kind[q] == DUST) visit(p, q);
            if (kind[q] != SOLID && kind[q - UP] == DUST) visit(p, q - UP);
            if (kind[p + UP] != SOLID && kind[q + UP] == DUST) visit(p, q + UP);
        }
    }
}

vector<vector<int>> pieces_of(const vector<int> &dust) {
    vector<vector<int>> out;
    vector<int> done;
    for (int p : dust) {
        if (find(done.begin(), done.end(), p) != done.end()) continue;
        flood(p);
        out.push_back(reached);
        done.insert(done.end(), reached.begin(), reached.end());
    }
    return out;
}

// Shortest dust path from `from` to any other cell of `all`. Adds the new cells to wire.
bool join(int net, const vector<int> &from, const vector<int> &all, vector<int> &wire) {
    static vector<float> best;
    static vector<int> back, valid, asked;
    static vector<char> target, free;
    static int run = 0;
    if (best.empty()) {
        best.resize(CELLS); back.resize(CELLS); valid.resize(CELLS); asked.resize(CELLS);
        target.resize(CELLS); free.resize(CELLS);
    }
    run++;
    for (int p : all) target[p] = 1;
    for (int p : from) target[p] = 0;
    priority_queue<pair<float, int>, vector<pair<float, int>>, greater<>> heap;
    for (int p : from) best[p] = 0, valid[p] = run, back[p] = -1, heap.push({0, p});
    int end = -1;
    while (!heap.empty() && end < 0) {
        auto [cost, p] = heap.top();
        heap.pop();
        if (cost > best[p]) continue;
        if (target[p]) { end = p; continue; }
        for (int d : SIDE)
            for (int dy : {0, 1, -1}) {
                int q = p + d + dy * UP;
                float c = cost + (dy ? 2 : 1);
                if (valid[q] == run && c >= best[q]) continue;
                if (!target[q]) {
                    if (asked[q] != run) asked[q] = run, free[q] = can_be_dust(net, q);
                    if (!free[q]) continue;
                }
                if (dy > 0 && kind[p + UP] == SOLID || dy < 0 && kind[p + d] == SOLID) continue;
                best[q] = c, valid[q] = run, back[q] = p;
                heap.push({c, q});
            }
    }
    for (int p : all) target[p] = 0;
    if (end < 0) return false;
    vector<int> path, lids;                     // a lid is the cell above the lower end of a slope
    for (int p = end; p >= 0; p = back[p]) path.push_back(p);
    for (size_t i = 0; i + 1 < path.size(); i++) {
        int dy = cell(path[i])[1] - cell(path[i + 1])[1];
        if (dy) lids.push_back((dy > 0 ? path[i + 1] : path[i]) + UP);
    }
    for (int l : lids)
        for (int p : path)
            if (p - UP == l) return false;
    for (int l : lids) no_solid[l] = 1;
    for (int p : path)
        if (!kind[p]) put_dust(net, p), wire.push_back(p);
    return true;
}

// No floor may be put above the lower end of a slope that is in use.
void protect_slopes(const vector<int> &dust) {
    for (int p : dust)
        for (int d : SIDE)
            if (kind[p + UP] != SOLID && kind[p + d + UP] == DUST && net_at[p + d + UP] == net_at[p])
                no_solid[p + UP] = 1;
}

// Routes what is missing and rates the state. Returns false if parts touch each other.
bool rate(State &s, vector<char> renew) {
    clear_grid();
    for (size_t i = 0; i < parts.size(); i++)
        if (stamp(parts[i], s.spots[i])) return false;
    vector<vector<int>> dust(nets.size());
    for (size_t i = 0; i < parts.size(); i++) {
        auto &at = s.spots[i];
        for (auto &b : parts[i].shapes[at.shape].blocks)
            if (b.kind == DUST) dust[b.net].push_back(id(b.x + at.x, b.y + at.y, b.z + at.z));
    }
    for (int n : order) {
        auto &wire = s.wires[n];
        if (renew[n]) wire.clear();
        size_t ok = 0;
        while (ok < wire.size() && can_be_dust(n, wire[ok])) put_dust(n, wire[ok++]);
        wire.resize(ok);                        // the rest is routed again
        dust[n].insert(dust[n].end(), wire.begin(), wire.end());
        protect_slopes(dust[n]);
    }

    static const vector<string> pulsed{"j", "p1", "p2", "p3", "q2", "np", "l2i", "l3o", "l4i"};
    s.bad = 0;
    s.bad_nets.clear();
    double extra = 0;
    map<int, int> level;                        // of the nets that end at comparators
    for (int n : order) {
        auto pieces = pieces_of(dust[n]);
        while (pieces.size() > 1) {
            sort(pieces.begin(), pieces.end(), [](auto &a, auto &b) { return a.size() < b.size(); });
            size_t before = s.wires[n].size();
            bool joined = false;
            for (auto &p : pieces)
                if ((joined = join(n, p, dust[n], s.wires[n]))) break;
            if (!joined) break;
            dust[n].insert(dust[n].end(), s.wires[n].begin() + before, s.wires[n].end());
            pieces = pieces_of(dust[n]);
        }
        // Dust on a pulsed net is work for the server in every cycle, so it costs more.
        extra += s.wires[n].size() * (count(pulsed.begin(), pulsed.end(), nets[n]) ? 1.6 : 0.6);
        if (pieces.size() > 1) {
            s.bad += 10 * (pieces.size() - 1);
            s.bad_nets.push_back(n);
            for (size_t i = 1; i < pieces.size(); i++) {
                int gap = 99;
                for (size_t j = 0; j < i; j++)
                    for (int p : pieces[i])
                        for (int q : pieces[j]) {
                            Cell a = cell(p), b = cell(q);
                            gap = min(gap, abs(a[0] - b[0]) + abs(a[1] - b[1]) + abs(a[2] - b[2]));
                        }
                extra += 5 * gap;
            }
            continue;
        }
        int weakest = 15;
        for (int p : dust[n]) {
            if (!driver[p]) continue;
            int top = 15;
            if (driver[p] > 1)                  // a comparator passes on the level it reads
                for (int d : SIDE)
                    if (kind[p + d] == DIODE && kind[p + 2 * d] == DUST && net_at[p + 2 * d] == driver[p] - 2)
                        top = level.count(p + 2 * d) ? level[p + 2 * d] : -9;
            flood(p);
            for (int q : reached) {
                int l = top - steps[q];
                weakest = min(weakest, l);
                if (n == SH || n == NP || n == HA || n == Q2 || n == L3O)
                    level[q] = level.count(q) ? min(level[q], l) : l;
            }
        }
        if (weakest < 1) s.bad += 2 + min(12, 1 - weakest), s.bad_nets.push_back(n);
    }
    // The two side inputs of the SHORT gate have to be at least as strong as SHORT.
    int rear = 0, side = 99;
    auto &at = s.spots[SHORT_PART];
    for (auto &b : parts[SHORT_PART].shapes[at.shape].blocks) {
        auto l = level.find(id(b.x + at.x, b.y + at.y, b.z + at.z));
        if (b.kind != DUST || l == level.end()) continue;
        if (b.net == SH) rear = l->second;
        else if (b.net == NP || b.net == HA) side = min(side, l->second);
    }
    if (side < rear) s.bad += 2 + rear - side, s.bad_nets.push_back(HA), s.bad_nets.push_back(NP);
    s.cost = s.bad + 0.06 * extra;
    return true;
}

// -- moves ------------------------------------------------------------------------------------
int any_level() { return 2 * below((TOP - 1) / 2); }

Spot anywhere(int i) {
    auto &p = parts[i];
    if (p.port) {
        int south = below(2);
        return {2 * (1 + below((X - 3) / 2)), 0, south ? Z - 2 : 0, south};
    }
    int o = below(8);
    auto &shape = p.shapes[o];
    int y = p.name == "reset" ? TOP - 1 : p.name == "gate" ? 0 : any_level();
    return {1 + below(max(1, X - 2 - shape.sx)), y, 1 + below(max(1, Z - 2 - shape.sz)), o};
}

Spot nudged(int i, Spot s) {
    auto &p = parts[i];
    if (uniform() < 0.1) return anywhere(i);
    if (p.port) {
        if (uniform() < 0.75) {
            s.x = max(2, s.x + (below(2) ? 2 : -2));
            if (s.x > X - 2) s.x -= 2;
        } else {
            s.shape ^= 1;
            s.z = s.shape ? Z - 2 : 0;
        }
        return s;
    }
    double r = uniform();
    if (r < 0.7) s.x += below(5) - 2, s.z += below(5) - 2;
    else if (r < 0.9) s.shape = below(8), s.x += below(3) - 1, s.z += below(3) - 1;
    else if (p.name != "reset" && p.name != "gate") s.y = any_level();
    auto &shape = p.shapes[s.shape];
    s.x = max(1, min(s.x, X - 1 - shape.sx));
    s.z = max(1, min(s.z, Z - 1 - shape.sz));
    return s;
}

int contacts(const vector<Spot> &s) {
    clear_grid();
    int n = 0;
    for (size_t i = 0; i < s.size(); i++) n += stamp(parts[i], s[i]);
    return n;
}

double wire_estimate(const vector<Spot> &s) {   // minimum spanning tree over the pins of each net
    vector<vector<vector<Cell>>> pins(nets.size());
    for (size_t i = 0; i < parts.size(); i++)
        for (auto [n, cells] : parts[i].shapes[s[i].shape].pins) {
            for (auto &c : cells) c = {c[0] + s[i].x, c[1] + s[i].y, c[2] + s[i].z};
            pins[n].push_back(cells);
        }
    auto distance = [](const vector<Cell> &a, const vector<Cell> &b) {
        int m = 999;
        for (auto &p : a)
            for (auto &q : b) m = min(m, abs(p[0] - q[0]) + 2 * abs(p[1] - q[1]) + abs(p[2] - q[2]));
        return m;
    };
    double total = 0;
    for (auto &c : pins) {
        vector<int> gap(c.size(), 999), done(c.size(), 0);
        int length = 0;
        if (!c.empty()) gap[0] = 0;
        for (size_t t = 0; t < c.size(); t++) {
            int next = -1;
            for (size_t j = 0; j < c.size(); j++)
                if (!done[j] && (next < 0 || gap[j] < gap[next])) next = j;
            done[next] = 1;
            length += gap[next];
            for (size_t j = 0; j < c.size(); j++)
                if (!done[j]) gap[j] = min(gap[j], distance(c[next], c[j]));
        }
        total += length + 3 * max(0, length - 13);
    }
    return total;
}

vector<Spot> rough_placement() {
    int n = parts.size();
    vector<Spot> s(n), best;
    for (int i = 0; i < n; i++) s[i] = anywhere(i);
    int touching = contacts(s);
    double wire = wire_estimate(s), best_wire = 1e9;
    const int STEPS = 150000;
    for (int step = 0; step < STEPS; step++) {
        double done = step / (double)STEPS, heat = 25 * pow(0.8 / 25, done), weight = 6 + 14 * done;
        auto t = s;
        int i = below(n), j = below(n);
        if (uniform() < 0.08 && parts[i].port && parts[j].port) swap(t[i], t[j]);
        else t[i] = nudged(i, t[i]);
        if (uniform() < 0.1) t[j] = nudged(j, t[j]);
        int c = contacts(t);
        double w = wire_estimate(t), worse = weight * (c - touching) + w - wire;
        if (worse > 0 && uniform() >= exp(-worse / heat)) continue;
        s = t, touching = c, wire = w;
        if (!c && w < best_wire) best_wire = w, best = s;
    }
    return best;
}

int main(int, char **arg) {
    X = atoi(arg[1]), Y = atoi(arg[2]), Z = atoi(arg[3]), TOP = Y - 1;
    rng.seed(atoi(arg[4]));
    double seconds = atof(arg[5]), per_run = atof(arg[6]);

    int count_parts, count_nets;
    cin >> count_parts >> count_nets;
    nets.resize(count_nets);
    for (auto &n : nets) cin >> n;
    for (int i = 0; i < count_parts; i++) {
        Part part;
        int shapes;
        cin >> part.name >> part.port >> shapes;
        while (shapes--) {
            Shape s;
            int blocks, dustless_cells, open_cells;
            cin >> blocks >> dustless_cells >> open_cells;
            map<Cell, int> dust;
            while (blocks--) {
                Block b;
                cin >> b.x >> b.y >> b.z >> b.kind >> b.net >> b.driver;
                s.blocks.push_back(b);
                s.sx = max(s.sx, b.x + 1), s.sz = max(s.sz, b.z + 1);
                if (b.kind == DUST) dust[{b.x, b.y, b.z}] = b.net;
            }
            for (Cell c; dustless_cells--;) cin >> c[0] >> c[1] >> c[2], s.dustless.push_back(c);
            for (Cell c; open_cells--;) cin >> c[0] >> c[1] >> c[2], s.open.push_back(c);
            while (!dust.empty()) {
                auto [first, net] = *dust.begin();
                dust.erase(dust.begin());
                vector<Cell> piece{first};
                for (size_t k = 0; k < piece.size(); k++)
                    for (auto [dx, dz] : {pair{1, 0}, {-1, 0}, {0, 1}, {0, -1}})
                        for (int dy : {-1, 0, 1}) {
                            Cell q{piece[k][0] + dx, piece[k][1] + dy, piece[k][2] + dz};
                            auto it = dust.find(q);
                            if (it != dust.end() && it->second == net) piece.push_back(q), dust.erase(it);
                        }
                s.pins.push_back({net, piece});
            }
            part.shapes.push_back(s);
        }
        if (part.name == "short") SHORT_PART = i;
        parts.push_back(part);
    }

    DY = Y + 2 * PAD + 1, DZ = Z + 2 * PAD, CELLS = (X + 2 * PAD) * DY * DZ, UP = DZ;
    SIDE[0] = 1, SIDE[1] = -1, SIDE[2] = DY * DZ, SIDE[3] = -DY * DZ;
    for (int i = 0; i < 12; i++) NEAR[i] = SIDE[i / 3] + (i % 3 - 1) * UP;
    inside.assign(CELLS, 0);
    for (int x = 1; x < X - 1; x++)
        for (int y = 1; y < Y; y++)
            for (int z = 1; z < Z - 1; z++) inside[id(x, y, z)] = 1;
    seen.assign(CELLS, 0), steps.assign(CELLS, 0);

    auto number = [&](const char *n) { return int(find(nets.begin(), nets.end(), n) - nets.begin()); };
    SH = number("sh"), NP = number("np"), HA = number("ha"), Q2 = number("q2"), L3O = number("l3o");
    order = {SH, NP, HA, Q2, L3O};
    vector<int> ends(count_nets, 0);
    for (auto &p : parts)
        for (auto &pin : p.shapes[0].pins) ends[pin.first]++;
    for (int n = 0; n < count_nets; n++)
        if (ends[n] > 1 && find(order.begin(), order.end(), n) == order.end()) order.push_back(n);

    auto begin = chrono::steady_clock::now();
    auto clock = [&] { return chrono::duration<double>(chrono::steady_clock::now() - begin).count(); };
    double printed = 1e9;
    while (clock() < seconds) {
        State now;
        now.spots = rough_placement();
        if (now.spots.empty()) continue;
        now.wires.resize(count_nets);
        rate(now, vector<char>(count_nets, 1));
        State best = now;
        double start = clock();
        while (clock() - start < per_run) {
            double heat = 5 * pow(0.15 / 5, (clock() - start) / per_run), u = uniform();
            State next = now;
            vector<char> renew(count_nets, 0);
            auto touch = [&](int i) { for (auto &p : parts[i].shapes[0].pins) renew[p.first] = 1; };
            int i = below(count_parts), j = below(count_parts);
            if (u < 0.15) {                     // other wires, same places
                for (int k = 1 + below(4); k--;) renew[order[below(order.size())]] = 1;
                if (!now.bad_nets.empty()) renew[now.bad_nets[below(now.bad_nets.size())]] = 1;
            } else if (u < 0.27) {
                if (!parts[i].port || !parts[j].port || i == j) continue;
                swap(next.spots[i], next.spots[j]);
                touch(i), touch(j);
            } else if (u < 0.45) {              // several parts one step the same way
                int dx = below(3) - 1, dz = below(3) - 1;
                if (!dx && !dz) continue;
                for (int k = 2 + below(4); k--; i = below(count_parts)) {
                    auto &s = next.spots[i];
                    if (!parts[i].port) s.x += dx, s.z += dz;
                    else if (dx && s.x + 2 * dx >= 2 && s.x + 2 * dx <= X - 2) s.x += 2 * dx;
                    touch(i);
                }
            } else {                            // one part, preferably on a net that failed
                if (!now.bad_nets.empty() && uniform() < 0.6) {
                    int n = now.bad_nets[below(now.bad_nets.size())];
                    vector<int> on;
                    for (int k = 0; k < count_parts; k++)
                        for (auto &p : parts[k].shapes[0].pins)
                            if (p.first == n) on.push_back(k);
                    i = on[below(on.size())];
                }
                next.spots[i] = nudged(i, next.spots[i]);
                touch(i);
            }
            if (uniform() < 0.3) {
                int a = below(order.size()), b = below(order.size());
                if ((a < SOURCES) == (b < SOURCES)) swap(order[a], order[b]);
            }
            if (!rate(next, renew)) continue;
            if (next.cost > now.cost && uniform() >= exp((now.cost - next.cost) / heat)) continue;
            now = next;
            if (now.cost < best.cost) best = now;
        }
        fprintf(stderr, "%dx%dx%d %.0f s: %d bad, cost %.1f", X, Y, Z, clock(), best.bad, best.cost);
        for (int n : best.bad_nets) fprintf(stderr, " %s", nets[n].c_str());
        fprintf(stderr, "\n");
        if (best.bad || best.cost >= printed) continue;
        printed = best.cost;
        printf("%d %d %d %.2f", X, Y, Z, printed);
        for (int i = 0; i < count_parts; i++) {
            auto &s = best.spots[i];
            printf(" %s,%d,%d,%d,%d", parts[i].name.c_str(), s.x, s.y, s.z, s.shape);
        }
        for (int n : order) {
            if (best.wires[n].empty()) continue;
            printf(" | %s", nets[n].c_str());
            for (int p : best.wires[n]) printf(" %d,%d,%d", cell(p)[0], cell(p)[1], cell(p)[2]);
        }
        printf("\n");
        fflush(stdout);
    }
}
