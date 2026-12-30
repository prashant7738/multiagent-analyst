import React, { useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import AppLayout from "@/layouts/AppLayout";
import Button from "@/components/ui/button";
import { Field, inputClass } from "@/components/ui/field";
import { useAuth } from "@/contexts/AuthContext";
import { loginUser } from "@/lib/api";

export default function LoginPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const { login } = useAuth();
  const [form, setForm] = useState({ email: "", password: "" });
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  const handleChange = (e) => {
    setForm((f) => ({ ...f, [e.target.name]: e.target.value }));
    setError("");
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!form.email || !form.password) {
      setError("Enter your email and password.");
      return;
    }
    setLoading(true);
    try {
      const response = await loginUser(form.email, form.password);
      login(response.user, response.token);
      navigate(location.state?.from?.pathname || "/analyze", { replace: true });
    } catch (err) {
      setError(err.message || "Could not sign you in. Try again.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <AppLayout size="form" className="flex flex-col justify-center">
      <h1 className="text-3xl font-bold">Welcome back</h1>
      <p className="mt-2 text-ink-secondary">Sign in to see your reports or start a new one.</p>

      <form onSubmit={handleSubmit} noValidate className="mt-8 flex flex-col gap-5">
        <Field label="Email" htmlFor="login-email">
          <input id="login-email" type="email" name="email" autoComplete="email" value={form.email} onChange={handleChange} className={inputClass()} />
        </Field>
        <Field label="Password" htmlFor="login-password">
          <input id="login-password" type="password" name="password" autoComplete="current-password" value={form.password} onChange={handleChange} className={inputClass()} />
        </Field>
        {error && <p role="alert" className="text-sm text-danger">{error}</p>}
        <Button type="submit" size="lg" disabled={loading}>{loading ? "Signing in…" : "Sign in"}</Button>
      </form>

      <div className="mt-6 flex flex-wrap justify-between gap-3 text-sm">
        <Link to="/forgot-password" className="text-accent-ink underline-offset-4 hover:underline">Forgot your password?</Link>
        <Link to="/signup" state={location.state} className="text-accent-ink underline-offset-4 hover:underline">Create an account</Link>
      </div>
    </AppLayout>
  );
}
