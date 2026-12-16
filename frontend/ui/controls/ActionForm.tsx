import {
  useCallback,
  useEffect,
  useId,
  useRef,
  useState,
  type CSSProperties,
  type FormEvent,
} from 'react';

export type ActionFieldOption = {
  value: string;
  label: string;
  disabled?: boolean;
};

export type ActionField = {
  name: string;
  label: string;
  options?: readonly ActionFieldOption[];
  /** Defaults to true. Empty or whitespace-only values fail validation when required. */
  required?: boolean;
};

export type ActionValues = Record<string, string>;

/** Explicit follow request. Each id is processed at most once. */
export type FollowIntent = {
  id: string;
  values: Readonly<Record<string, string>>;
};

/**
 * Reports values the form actually holds after a follow intent was applied,
 * or null when the intent was refused (not ready, invalid, dirty conflict).
 */
export type FollowReadback = (id: string, values: ActionValues | null) => void;

/** Standalone button, independent of form submission and validation. */
export type ActionButton = {
  key: string;
  label: string;
  onClick: () => void;
  disabled?: boolean;
  title?: string;
};

export type ActionFormProps = {
  fields: readonly ActionField[];
  /** Manual submit. Called with actual form values only when valid. */
  onSubmit?: (values: ActionValues) => void | Promise<void>;
  /** Explicit follow request; omit or pass null for manual-only use. */
  intent?: FollowIntent | null;
  readback: FollowReadback;
  /** Follows are refused while false. Defaults to true. */
  ready?: boolean;
  /** Extra validation; returns field name -> message. */
  validate?: (values: ActionValues) => Readonly<Record<string, string>>;
  initialValues?: Readonly<Partial<ActionValues>>;
  actions?: readonly ActionButton[];
  submitLabel?: string;
  disabled?: boolean;
  className?: string;
};

function buildInitial(
  fields: readonly ActionField[],
  initialValues?: Readonly<Partial<ActionValues>>,
): ActionValues {
  const values: ActionValues = {};
  for (const field of fields) {
    const given = initialValues?.[field.name];
    values[field.name] =
      typeof given === 'string' && isAllowed(field, given) ? given : '';
  }
  return values;
}

function isAllowed(field: ActionField, value: string): boolean {
  if (!field.options) return true;
  if (value === '' && field.required === false) return true;
  return field.options.some((option) => option.value === value && !option.disabled);
}

function validateValues(
  fields: readonly ActionField[],
  values: ActionValues,
  validate?: (values: ActionValues) => Readonly<Record<string, string>>,
): Record<string, string> {
  const errors: Record<string, string> = {};
  for (const field of fields) {
    const value = values[field.name] ?? '';
    const required = field.required !== false;
    if (required && value.trim() === '') {
      errors[field.name] = '必填';
      continue;
    }
    if (!isAllowed(field, value)) {
      errors[field.name] = '请选择有效选项';
    }
  }
  if (validate) {
    const extra = validate({ ...values });
    for (const [name, message] of Object.entries(extra)) {
      if (message) errors[name] = message;
    }
  }
  return errors;
}

const highlightStyle: CSSProperties = {
  background: '#fff7e6',
  outline: '2px solid #faad14',
  outlineOffset: '1px',
};

export default function ActionForm({
  fields,
  onSubmit,
  intent,
  readback,
  ready = true,
  validate,
  initialValues,
  actions,
  submitLabel = '提交',
  disabled = false,
  className,
}: ActionFormProps) {
  const baseId = useId();
  const form = useRef<HTMLFormElement>(null);
  const [values, setValues] = useState<ActionValues>(() =>
    buildInitial(fields, initialValues),
  );
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [highlighted, setHighlighted] = useState<ReadonlySet<string>>(
    () => new Set<string>(),
  );
  const [pending, setPending] = useState(false);

  const valuesRef = useRef(values);
  const fieldsRef = useRef(fields);
  const validateRef = useRef(validate);
  const readbackRef = useRef(readback);
  const readyRef = useRef(ready);
  const dirtyRef = useRef(false);
  const seenIdsRef = useRef<Set<string>>(new Set());
  const following = useRef<string | undefined>(undefined);
  following.current = intent?.id;
  const pendingRef = useRef(false);

  fieldsRef.current = fields;
  validateRef.current = validate;
  readbackRef.current = readback;
  readyRef.current = ready && !disabled && !pending;

  const commitValues = useCallback((next: ActionValues) => {
    valuesRef.current = next;
    setValues(next);
  }, []);

  const applyIntent = useCallback(
    (current: FollowIntent) => {
      const id = current.id;
      if (!id || seenIdsRef.current.has(id)) return;
      seenIdsRef.current.add(id);

      const report = (result: ActionValues | null) => {
        readbackRef.current(id, result);
      };

      if (!readyRef.current || pendingRef.current) {
        report(null);
        return;
      }
      if (dirtyRef.current) {
        report(null);
        return;
      }

      const declared = fieldsRef.current;
      const byName = new Map(declared.map((field) => [field.name, field]));
      const requested = current.values;
      if (!requested || typeof requested !== 'object') {
        report(null);
        return;
      }

      const proposed: ActionValues = { ...valuesRef.current };
      const assignedNames: string[] = [];
      let unknownOrBad = false;
      for (const name of Object.keys(requested)) {
        const field = byName.get(name);
        const raw = requested[name];
        if (!field || typeof raw !== 'string') {
          unknownOrBad = true;
          continue;
        }
        proposed[name] = raw;
        assignedNames.push(name);
      }

      const nextErrors = validateValues(declared, proposed, validateRef.current);
      if (unknownOrBad || Object.keys(nextErrors).length > 0) {
        setErrors(nextErrors);
        report(null);
        return;
      }

      const actual: ActionValues = {};
      for (const field of declared) {
        actual[field.name] = proposed[field.name] ?? '';
      }

      commitValues(actual);
      dirtyRef.current = false;
      setErrors({});
      setHighlighted(new Set(assignedNames));
      // Read back mounted controls only after React has updated them.
      requestAnimationFrame(() => {
        const node = form.current;
        if (following.current !== id || !node?.isConnected || dirtyRef.current || !readyRef.current) return report(null);
        const data = new FormData(node);
        const observed: ActionValues = {};
        for (const field of declared) {
          const live = data.get(field.name);
          if (typeof live !== "string" || live !== actual[field.name]) return report(null);
          observed[field.name] = live;
        }
        report(observed);
      });
    },
    [commitValues],
  );

  useEffect(() => {
    if (!intent) return;
    applyIntent(intent);
  }, [intent, ready, applyIntent]);

  const changeField = (name: string, value: string) => {
    const next = { ...valuesRef.current, [name]: value };
    commitValues(next);
    dirtyRef.current = true;
    setHighlighted((prev) => {
      if (!prev.has(name)) return prev;
      const copy = new Set(prev);
      copy.delete(name);
      return copy;
    });
    const nextErrors = validateValues(fieldsRef.current, next, validateRef.current);
    setErrors((prev) => {
      if (!prev[name] && !nextErrors[name]) return prev;
      const copy = { ...prev };
      if (nextErrors[name]) copy[name] = nextErrors[name];
      else delete copy[name];
      return copy;
    });
  };

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (intent || disabled || pendingRef.current) return;
    const current = { ...valuesRef.current };
    const nextErrors = validateValues(fieldsRef.current, current, validateRef.current);
    setErrors(nextErrors);
    if (Object.keys(nextErrors).length > 0) return;
    if (!onSubmit) return;
    try {
      pendingRef.current = true;
      setPending(true);
      await onSubmit(current);
      dirtyRef.current = false;
    } finally {
      pendingRef.current = false;
      setPending(false);
    }
  };

  return (
    <form ref={form} className={className} onSubmit={handleSubmit} noValidate>
      {fields.map((field) => {
        const inputId = `${baseId}-${field.name}`;
        const errorId = `${inputId}-error`;
        const value = values[field.name] ?? '';
        const error = errors[field.name];
        const lit = highlighted.has(field.name);
        const shared = {
          id: inputId,
          name: field.name,
          value,
          disabled: disabled || pending,
          'aria-invalid': error ? true : undefined,
          'aria-describedby': error ? errorId : undefined,
          'data-highlighted': lit ? 'true' : undefined,
          style: lit ? highlightStyle : undefined,
        } as const;
        return (
          <div key={field.name}>
            <label htmlFor={inputId}>{field.label}</label>
            {field.options ? (
              <select
                {...shared}
                onChange={(event) => changeField(field.name, event.target.value)}
              >
                {field.required !== false && (
                  <option value="" disabled>
                    请选择
                  </option>
                )}
                {field.options.map((option) => (
                  <option
                    key={option.value}
                    value={option.value}
                    disabled={option.disabled}
                  >
                    {option.label}
                  </option>
                ))}
              </select>
            ) : (
              <input
                {...shared}
                type="text"
                onChange={(event) => changeField(field.name, event.target.value)}
              />
            )}
            {error && <span id={errorId}>{error}</span>}
          </div>
        );
      })}
      <div>
        <button type="submit" disabled={!!intent || disabled || pending}>
          {submitLabel}
        </button>
        {actions?.map((action) => (
          <button
            key={action.key}
            type="button"
            title={action.title}
            disabled={!!intent || disabled || pending || action.disabled}
            onClick={action.onClick}
          >
            {action.label}
          </button>
        ))}
      </div>
    </form>
  );
}
