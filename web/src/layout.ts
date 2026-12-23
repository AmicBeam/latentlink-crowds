// Pure release-planning experiment. The component catalogue and release notes
// come from the application. Users and models supply only enumerated choices.
const choices = {
  "web.start": ["discover", "conversation", "goals"],
  "web.density": ["normal", "compact", "spacious"],
  "discover.goals": ["beforeResults", "afterResults", "collapsed"],
  "discover.image": ["visible", "hidden"],
  "mobile.density": ["normal", "compact", "spacious"],
} as const;

type Field = keyof typeof choices;
type Layout = { [K in Field]?: (typeof choices)[K][number] };
type Feature = { id: string; description: string };
type Release = {
  version: string;
  defaults: Layout;
  features: Feature[];
};
type Profile = {
  base: string;
  overrides: Layout;
  introduced: string[];
};
type Conflict = {
  field: Field;
  previous: string;
  personal: string;
  proposed?: string;
  options: ("keep" | "follow")[];
};

function validate(values: Layout) {
  for (const [field, value] of Object.entries(values)) {
    if (
      !Object.hasOwn(choices, field) ||
      !(choices[field as Field] as readonly string[]).includes(value)
    )
      throw new Error("Unsupported layout setting: " + field);
  }
}

// No writes during startup. A caller can preview this plan repeatedly.
// An absent override means follow future defaults, even after a rollback.
export function planLayout(
  base: Release,
  profile: Profile,
  next: Release,
  answers: Partial<Record<Field, "keep" | "follow">> = {},
) {
  if (base.version !== profile.base)
    throw new Error("Missing matching layout base");
  validate(base.defaults);
  validate(next.defaults);
  validate(profile.overrides);
  const conflicts: Conflict[] = [];
  const overrides = { ...profile.overrides };
  for (const key of Object.keys(overrides) as Field[]) {
    const previous = base.defaults[key];
    const proposed = next.defaults[key];
    const personal = overrides[key]!;
    if (previous === undefined) throw new Error("Unknown base field: " + key);
    if (previous === proposed || personal === proposed) continue;
    const options: Conflict["options"] =
      proposed === undefined ? ["follow"] : ["keep", "follow"];
    const answer = answers[key];
    if (answer === "follow") delete overrides[key];
    else if (answer !== "keep" || !options.includes("keep"))
      conflicts.push({ field: key, previous, personal, proposed, options });
  }

  const seen = new Set(profile.introduced);
  const introductions = next.features.filter(
    (feature) => !seen.has(feature.id),
  );
  return {
    conflicts,
    introductions,
    // Only the caller can acknowledge introductions after they are displayed.
    candidate: conflicts.length
      ? null
      : {
          base: next.version,
          overrides,
          introduced: [...seen],
        },
  };
}
