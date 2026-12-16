import {
  useCallback,
  useId,
  useRef,
  useState,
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

export default function ActionForm({
  fields,
  onSubmit,
  validate,
  initialValues,
  actions,
  submitLabel = '提交',
  disabled = false,
  className,
}: ActionFormProps) {
  const baseId = useId();
  const [values, setValues] = useState<ActionValues>(() =>
    buildInitial(fields, initialValues),
  );
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [pending, setPending] = useState(false);

  const valuesRef = useRef(values);
  const fieldsRef = useRef(fields);
  const validateRef = useRef(validate);
  const pendingRef = useRef(false);

  fieldsRef.current = fields;
  validateRef.current = validate;
  const commitValues = useCallback((next: ActionValues) => {
    valuesRef.current = next;
    setValues(next);
  }, []);

  const changeField = (name: string, value: string) => {
    const next = { ...valuesRef.current, [name]: value };
    commitValues(next);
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
    if (disabled || pendingRef.current) return;
    const current = { ...valuesRef.current };
    const nextErrors = validateValues(fieldsRef.current, current, validateRef.current);
    setErrors(nextErrors);
    if (Object.keys(nextErrors).length > 0) return;
    if (!onSubmit) return;
    try {
      pendingRef.current = true;
      setPending(true);
      await onSubmit(current);
    } finally {
      pendingRef.current = false;
      setPending(false);
    }
  };

  return (
    <form className={className} onSubmit={handleSubmit} noValidate>
      {fields.map((field) => {
        const inputId = `${baseId}-${field.name}`;
        const errorId = `${inputId}-error`;
        const value = values[field.name] ?? '';
        const error = errors[field.name];
        const shared = {
          id: inputId,
          name: field.name,
          value,
          disabled: disabled || pending,
          'aria-invalid': error ? true : undefined,
          'aria-describedby': error ? errorId : undefined,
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
        <button type="submit" disabled={disabled || pending}>
          {submitLabel}
        </button>
        {actions?.map((action) => (
          <button
            key={action.key}
            type="button"
            title={action.title}
            disabled={disabled || pending || action.disabled}
            onClick={action.onClick}
          >
            {action.label}
          </button>
        ))}
      </div>
    </form>
  );
}
