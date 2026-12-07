import readline from "node:readline";
import { calculate, Generations, Pokemon, Move, Field } from "@smogon/calc";

const genCache = new Map();

function getGen(genNum) {
  const num = Number(genNum) || 9;
  if (!genCache.has(num)) {
    genCache.set(num, Generations.get(num));
  }
  return genCache.get(num);
}

function toId(val) {
  return String(val || "").toLowerCase().replace(/[^a-z0-9]/g, "");
}

function resolveName(registry, raw) {
  const clean = String(raw || "").trim();
  if (!clean) return "";
  const id = toId(clean);
  if (registry && typeof registry.get === "function") {
    const entry = registry.get(id);
    if (entry && entry.name) return entry.name;
  }
  return clean;
}

function titleCaseType(raw) {
  const s = String(raw || "").trim().toLowerCase();
  if (!s) return undefined;
  return s.charAt(0).toUpperCase() + s.slice(1);
}

function mapStatus(raw) {
  const s = String(raw || "").trim().toLowerCase();
  if (!s) return undefined;
  if (s === "brn" || s === "par" || s === "psn" || s === "tox" || s === "slp" || s === "frz") {
    return s;
  }
  return undefined;
}

function buildPokemon(gen, spec) {
  const speciesName = resolveName(gen.species, spec.species);
  const opts = {
    level: Number(spec.level) || 80,
    evs: spec.evs || { hp: 85, atk: 85, def: 85, spa: 85, spd: 85, spe: 85 },
  };
  const ability = resolveName(gen.abilities, spec.ability);
  if (ability) opts.ability = ability;
  const item = resolveName(gen.items, spec.item);
  if (item) opts.item = item;
  const status = mapStatus(spec.status);
  if (status) opts.status = status;
  if (spec.boosts && typeof spec.boosts === "object") {
    const boosts = {};
    for (const k of ["atk", "def", "spa", "spd", "spe"]) {
      const v = Number(spec.boosts[k] || 0);
      if (v) boosts[k] = Math.max(-6, Math.min(6, v));
    }
    if (Object.keys(boosts).length > 0) opts.boosts = boosts;
  }
  const tera = titleCaseType(spec.tera_type);
  if (tera) opts.teraType = tera;

  if (spec.base_stats && typeof spec.base_stats === "object") {
    opts.overrides = { baseStats: spec.base_stats };
  }

  const mon = new Pokemon(gen, speciesName, opts);
  const maxHP = mon.maxHP() || 1;
  if (typeof spec.hp_pct === "number" && spec.hp_pct > 0 && spec.hp_pct < 100) {
    mon.originalCurHP = Math.max(1, Math.min(maxHP, Math.round((maxHP * spec.hp_pct) / 100)));
  }
  return mon;
}

function buildField(req) {
  const f = req.field || {};
  const fieldOpts = {};
  if (f.weather) fieldOpts.weather = f.weather;
  if (f.terrain) fieldOpts.terrain = f.terrain;
  if (f.isGravity) fieldOpts.isGravity = true;
  if (f.attackerSide && typeof f.attackerSide === "object") {
    fieldOpts.attackerSide = {
      isTailwind: Boolean(f.attackerSide.isTailwind),
    };
  }
  if (f.defenderSide && typeof f.defenderSide === "object") {
    fieldOpts.defenderSide = {
      isReflect: Boolean(f.defenderSide.isReflect),
      isLightScreen: Boolean(f.defenderSide.isLightScreen),
      isAuroraVeil: Boolean(f.defenderSide.isAuroraVeil),
      isTailwind: Boolean(f.defenderSide.isTailwind),
      isSR: Boolean(f.defenderSide.isSR),
      spikes: Number(f.defenderSide.spikes || 0),
      isSeeded: Boolean(f.defenderSide.isSeeded),
    };
  }
  return new Field(fieldOpts);
}

const rl = readline.createInterface({
  input: process.stdin,
  crlfDelay: Infinity,
});

rl.on("line", (line) => {
  const trimmed = line.trim();
  if (!trimmed) return;
  try {
    const req = JSON.parse(trimmed);
    const gen = getGen(req.gen || 9);
    const atk = buildPokemon(gen, req.attacker || {});
    const fld = buildField(req);
    if (req.op === "stats") {
      const dummyDef = buildPokemon(gen, req.defender || req.attacker || {});
      const res = calculate(gen, atk, dummyDef, new Move(gen, "Tackle"), fld);
      process.stdout.write(
        JSON.stringify({
          ok: true,
          stats: res.attacker.stats,
          raw_stats: res.attacker.rawStats,
        }) + "\n"
      );
      return;
    }
    const def = buildPokemon(gen, req.defender || {});
    const mvSpec = req.move || {};
    const mvName = resolveName(gen.moves, mvSpec.id || mvSpec.name);
    const mvOpts = {};
    if (mvSpec.useZ) mvOpts.useZ = true;
    const mv = new Move(gen, mvName, mvOpts);
    const result = calculate(gen, atk, def, mv, fld);
    const range = result.range();
    const minDmg = Number(range[0] || 0);
    const maxDmg = Number(range[1] || 0);
    const defMaxHP = def.maxHP() || 1;
    let ko = null;
    try {
      if (maxDmg > 0) {
        ko = result.kochance();
      }
    } catch (_) {
      ko = null;
    }
    process.stdout.write(
      JSON.stringify({
        ok: true,
        min_pct: (100.0 * minDmg) / defMaxHP,
        max_pct: (100.0 * maxDmg) / defMaxHP,
        min_dmg: minDmg,
        max_dmg: maxDmg,
        def_max_hp: defMaxHP,
        hits: Number((result.move && result.move.hits) || 1),
        ko_n: ko && ko.n != null ? Number(ko.n) : null,
        ko_chance: ko && ko.chance != null ? Number(ko.chance) : null,
        ko_text: ko && ko.text ? String(ko.text) : "",
      }) + "\n"
    );
  } catch (err) {
    process.stdout.write(
      JSON.stringify({ ok: false, error: String(err && err.message ? err.message : err) }) + "\n"
    );
  }
});
