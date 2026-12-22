// GRCh37 (build 37) chromosome lengths and centromere spans (UCSC hg19 gap table), the build
// GEDmatch segment positions are on. X is 23.

export const CHROMOSOMES = [...Array.from({ length: 22 }, (_, i) => i + 1), 23];

export const LENGTH: Record<number, number> = {
  1: 249250621, 2: 243199373, 3: 198022430, 4: 191154276, 5: 180915260,
  6: 171115067, 7: 159138663, 8: 146364022, 9: 141213431, 10: 135534747,
  11: 135006516, 12: 133851895, 13: 115169878, 14: 107349540,
  15: 102531392, 16: 90354753, 17: 81195210, 18: 78077248, 19: 59128983,
  20: 63025520, 21: 48129895, 22: 51304566, 23: 155270560,
};

export const CENTROMERE: Record<number, [number, number]> = {
  1: [121535434, 124535434], 2: [92326171, 95326171], 3: [90504854, 93504854],
  4: [49660117, 52660117], 5: [46405641, 49405641], 6: [58830166, 61830166],
  7: [58054331, 61054331], 8: [43838887, 46838887], 9: [47367679, 50367679],
  10: [39254935, 42254935], 11: [51644205, 54644205], 12: [34856694, 37856694],
  13: [16000000, 19000000], 14: [16000000, 19000000], 15: [17000000, 20000000],
  16: [35335801, 38335801], 17: [22263006, 25263006], 18: [15460898, 18460898],
  19: [24681782, 27681782], 20: [26369569, 29369569], 21: [11288129, 14288129],
  22: [13000000, 16000000], 23: [58632012, 61632012],
};

export const chrName = (c: number) => (c === 23 ? "X" : String(c));

/** "1,7,X" -> [1, 7, 23]; blank or nothing valid -> every chromosome. */
export function parseChromosomes(s: string | undefined): number[] {
  const out = (s ?? "").split(/[,;\s]+/).map((p) => p.trim().toUpperCase())
    .map((p) => (p === "X" ? 23 : Number(p))).filter((n) => CHROMOSOMES.includes(n));
  return out.length ? [...new Set(out)].sort((a, b) => a - b) : [];
}
