import {
  Select,
  SelectTrigger,
  SelectValue,
  SelectContent,
  SelectItem,
} from "@/components/ui/select";
import { Label } from "@/components/ui/label";

/* Compat wrapper preserving the native-select contract:
   onChange receives the option VALUE (string), not an event. */
export default function SelectField({ label, value, onChange, options }) {
  return (
    <div className="mb-2.5">
      <Label className="mb-1">{label}</Label>
      <Select
        selectedKey={value ?? null}
        onSelectionChange={(key) => onChange(key)}
        aria-label={label}
      >
        <SelectTrigger>
          <SelectValue>
            {options.find((opt) => opt.value === value)?.label ?? value}
          </SelectValue>
        </SelectTrigger>
        <SelectContent>
          {options.map((opt) => (
            <SelectItem key={opt.value} id={opt.value}>
              {opt.label}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  );
}
