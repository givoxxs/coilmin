/** A text with {placeholders}, or one form per plural category (chosen by the `count` parameter). */
export type Entry = string | { one: string; other: string }

/** The shape a translation must have: exactly the keys of the English file. Vietnamese has no plural forms. */
export type Translation<English extends Record<string, Entry>> = {
  readonly [Key in keyof English]: English[Key] extends string ? string : { other: string }
}
