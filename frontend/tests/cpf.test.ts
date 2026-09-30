import { describe, expect, it } from "vitest";
import { isValidCpf, maskCpf } from "@/lib/cpf";

describe("isValidCpf", () => {
  it.each([
    ["529.982.247-25", true],
    ["52998224725", true],
    ["900.000.001-75", true],
    ["529.982.247-24", false],
    ["111.111.111-11", false],
    ["123", false],
    ["", false],
  ])("%s -> %s", (cpf, expected) => expect(isValidCpf(cpf)).toBe(expected));
});

describe("maskCpf", () => {
  it.each([
    ["529", "529"],
    ["5299", "529.9"],
    ["5299822", "529.982.2"],
    ["529982247", "529.982.247"],
    ["5299822472", "529.982.247-2"],
    ["52998224725999", "529.982.247-25"],
    ["529.982.247-25", "529.982.247-25"],
  ])("%s -> %s", (input, expected) => expect(maskCpf(input)).toBe(expected));
});
