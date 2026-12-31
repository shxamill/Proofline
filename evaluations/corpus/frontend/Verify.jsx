import { useEffect } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { post } from "./api";

export default function Verify() {
  const [params] = useSearchParams();
  const navigate = useNavigate();

  useEffect(() => {
    // The page only asks. The server looks the payment up at Stripe.
    post("/api/order/verify", { orderId: params.get("orderId") }).then(({ paid }) =>
      navigate(paid ? "/my-orders" : "/cart"),
    );
  }, []);

  return <p>Checking your payment…</p>;
}
