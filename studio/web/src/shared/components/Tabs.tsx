import { Button } from "./Button";

export function Tabs({
  items,
  value,
  onSelect,
}: {
  items: string[];
  value: string;
  onSelect: (item: string) => void;
}) {
  return (
    <div className="primer-tabs" role="tablist">
      {items.map((i) => {
        const active = value === i;
        return (
          <Button
            key={i}
            variant="invisible"
            size="small"
            className={"primer-tab" + (active ? " is-active" : "")}
            aria-pressed={active}
            onClick={() => onSelect(i)}
          >
            {i}
          </Button>
        );
      })}
    </div>
  );
}
