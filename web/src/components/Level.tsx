/** A player's level, as a tag that gets bolder the higher it is. */
export const Level = ({ name }: { name: string }) => (
  <span className={`level level-${name.toLowerCase()}`}>{name}</span>
);
