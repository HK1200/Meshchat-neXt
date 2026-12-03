// SPDX-License-Identifier: 0BSD
import { describe, expect, it } from "vitest";
import MicronParser from "../../vendor/micron-parser-js/js/micron-parser.js";

describe("Micron heading anchors", () => {
    it.each([
        [null, ""],
        ["", ""],
        ["---", ""],
        ["  Hello, WORLD!  ", "hello-world"],
        ["a---b___c\nd", "a-b-c-d"],
        ["`FabcHeading `!bold`!", "heading-bold"],
        ["`FTaabbccColor `:target`_Label", "color-label"],
        ["`[link`destination]", "link-destination"],
        ["Ångström 東京 Road 42", "ngstr-m-road-42"],
        ["a--\n--", "a"],
        [137, "137"],
    ])("preserves the published anchor for %j", (input, anchor) => {
        expect(MicronParser.slugifyMicron(input)).toBe(anchor);
    });

    it("handles long remote headings without trimming a repeated suffix", () => {
        const edge = "-".repeat(1_000_000);
        expect(MicronParser.slugifyMicron(`${edge}Start${edge}End${edge}`)).toBe("start-end");
        expect(MicronParser.slugifyMicron(edge)).toBe("");
        expect(MicronParser.slugifyMicron("A".repeat(1_000_000))).toBe("a".repeat(1_000_000));
    });
});
