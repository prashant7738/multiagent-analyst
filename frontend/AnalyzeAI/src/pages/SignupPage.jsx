import React, { useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import AppLayout from "@/layouts/AppLayout";
import Button from "@/components/ui/button";
import { Field, inputClass } from "@/components/ui/field";
import { useAuth } from "@/contexts/AuthContext";
import { signupUser } from "@/lib/api";

const FIELDS = [
  { name: "name", label: "Your name", type: "text", autoComplete: "name" },
  { name: "email", label: "Email", type: "email", autoComplete: "email" },
  { name: "password", label: "Password", type: "password", autoComplete: "new-password", help: "At least 8 characters." },
  { name: "confirm", label: "Password again", type: "password", autoComplete: "new-password" },
];

function validate(form) {
  const errors = {};
  if (!form.name.trim()) errors.name = "Enter your name.";
  if (!form.email.includes("@")) errors.email = "Enter a full email address, like name@example.com.";
  if (form.password.length < 8) errors.password = "Use at least 8 characters.";
  if (form.password !== form.confirm) errors.confirm = "The two passwords are different.";
  return errors;
}

export default function SignupPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const { login } = useAuth();
  const [form, setForm] = useState({ name: "", email: "", password: "", confirm: "" });
  const [errors, setErrors] = useState({});
  const [loading, setLoading] = useState(false);

  const handleChange = ({ target }) => {
    setForm((f) => ({ ...f, [target.name]: target.value }));
    setErrors((prev) => ({ ...prev, [target.name]: "", form: "" }));
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    const found = validate(form);
    setErrors(found);
    if (Object.keys(found).length) return;
    setLoading(true);
    try {
      const response = await signupUser({ name: form.name, email: form.email, password: form.password });
      login(response.user, response.token);
      navigate(location.state?.from?.pathname || "/analyze", { replace: true });
    } catch (err) {
      setErrors({ form: err.message || "Could not create the account. Try again." });
      setLoading(false);
    }
  };

  return (
    <AppLayout size="form" className="flex flex-col justify-center">
      <h1 className="text-3xl font-bold">Create your account</h1>
      <p className="mt-2 text-ink-secondary">Then upload a sales file and read your first report.</p>

      <form onSubmit={handleSubmit} noValidate className="mt-8 flex flex-col gap-5">
        {FIELDS.map(({ name, label, help, ...input }) => (
          <Field key={name} label={label} help={help} htmlFor={`signup-${name}`} error={errors[name]}>
            <input
              id={`signup-${name}`} name={name} value={form[name]} onChange={handleChange}
              aria-invalid={Boolean(errors[name])} className={inputClass({ invalid: Boolean(errors[name]) })} {...input}
            />
          </Field>
        ))}
        {errors.form && <p role="alert" className="text-sm text-danger">{errors.form}</p>}
        <Button type="submit" size="lg" disabled={loading}>{loading ? "Creating account…" : "Create account"}</Button>
      </form>

      <p className="mt-6 text-sm text-ink-secondary">
        Already have an account?{" "}
        <Link to="/login" state={location.state} className="text-accent-ink underline-offset-4 hover:underline">Sign in</Link>
      </p>
    </AppLayout>
  );
}
