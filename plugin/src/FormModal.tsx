import { ConfirmModal, TextField, showModal } from "@decky/ui";
import { useState } from "react";

// Typing straight into a TextField inside the Quick Access Menu is unreliable with the on-screen
// keyboard (input gets cut off after a couple of characters), so text is entered in a modal instead.

export interface FormField {
  key: string;
  label: string;
  initial?: string;
  password?: boolean;
  /** Normalizes every change (e.g. keep digits only). */
  filter?: (value: string) => string;
}

interface FormModalProps {
  title: string;
  description?: string;
  okText: string;
  fields: FormField[];
  isValid?: (values: Record<string, string>) => boolean;
  onSubmit: (values: Record<string, string>) => void;
  closeModal?: () => void;
}

function FormModal({ title, description, okText, fields, isValid, onSubmit, closeModal }: FormModalProps) {
  const [values, setValues] = useState<Record<string, string>>(() =>
    Object.fromEntries(fields.map((f) => [f.key, f.initial ?? ""])),
  );

  return (
    <ConfirmModal
      strTitle={title}
      strDescription={description}
      strOKButtonText={okText}
      bOKDisabled={isValid ? !isValid(values) : false}
      closeModal={closeModal}
      onOK={() => onSubmit(values)}
    >
      {fields.map((f, i) => (
        <TextField
          key={f.key}
          label={f.label}
          value={values[f.key]}
          bIsPassword={f.password}
          focusOnMount={i === 0}
          onChange={(e) => {
            const raw = e.target.value;
            setValues((v) => ({ ...v, [f.key]: f.filter ? f.filter(raw) : raw }));
          }}
        />
      ))}
    </ConfirmModal>
  );
}

/** Opens the form; resolves with the entered values, or null when cancelled. */
export function askForm(props: Omit<FormModalProps, "onSubmit" | "closeModal">): Promise<Record<string, string> | null> {
  return new Promise((resolve) => {
    let submitted = false;
    showModal(
      <FormModal
        {...props}
        onSubmit={(values) => {
          submitted = true;
          resolve(values);
        }}
      />,
      undefined,
      { fnOnClose: () => !submitted && resolve(null) },
    );
  });
}

/** Yes/no question in a modal; resolves true only when confirmed. */
export function askConfirm(title: string, description: string, okText: string): Promise<boolean> {
  return new Promise((resolve) => {
    let confirmed = false;
    showModal(
      <ConfirmModal
        strTitle={title}
        strDescription={description}
        strOKButtonText={okText}
        bDestructiveWarning
        onOK={() => {
          confirmed = true;
          resolve(true);
        }}
      />,
      undefined,
      { fnOnClose: () => !confirmed && resolve(false) },
    );
  });
}
