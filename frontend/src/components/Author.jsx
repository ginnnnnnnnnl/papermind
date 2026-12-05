// A person's name as group members see it: display name, with username,
// affiliation and bio on hover/focus (PS3, U3: "a brief description of us so
// we can break the ice"). Email is never shown.
export default function Author({ name, profile }) {
  const display = profile?.display_name || name;
  const details = [
    `@${profile?.username || name}`,
    profile?.affiliation,
    profile?.bio,
  ].filter(Boolean).join(" · ");
  return (
    <strong className="author" title={details} tabIndex={0}>
      {display}
    </strong>
  );
}
