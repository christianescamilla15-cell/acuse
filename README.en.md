# Courier · `acuse`

[![ci](https://github.com/christianescamilla15-cell/acuse/actions/workflows/ci.yml/badge.svg)](https://github.com/christianescamilla15-cell/acuse/actions/workflows/ci.yml)
[![plataforma](https://github.com/christianescamilla15-cell/acuse/actions/workflows/plataforma.yml/badge.svg)](https://github.com/christianescamilla15-cell/acuse/actions/workflows/plataforma.yml)
[![seguridad](https://github.com/christianescamilla15-cell/acuse/actions/workflows/seguridad.yml/badge.svg)](https://github.com/christianescamilla15-cell/acuse/actions/workflows/seguridad.yml)

[Español](README.md) · **English**

**A bank saying yes doesn't mean it has the payment.**

Courier sends payment orders to banks and doesn't call one delivered until the bank confirms, with a signature, what it
actually stored. This repository holds the service, the platform it runs on (Kubernetes, Terraform, Helm, PostgreSQL and
Prometheus) and a lab that breaks all of it in seven ways while payments keep coming in.

The code and the detailed docs are in Spanish; this page covers what you need to judge the project.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/evidencia/corrida-en-oscuro.svg">
  <img src="docs/evidencia/corrida-en-claro.svg" alt="Someone deletes a network rule: successful sends go up and not one payment is confirmed. With the rule gone, sends answered by banco-norte go up, because whatever nobody confirms goes out again. The age of the oldest unconfirmed payment reaches 105 seconds. banco-sur doesn't fall behind.">
</picture>

Failure 5 is the one most systems miss. Someone deletes, by hand, the network rule the bank uses to report back what it
stored. The bank keeps answering "received", so the sender never sees a single error. The alert fires after **91 s**
because it watches something else: how long the oldest unconfirmed payment has been waiting.

## Seven failures in one run

| | Failure | What happened | Without accepting payments |
|---:|---|---|---:|
| 1 | An API replica dies | The other two keep accepting. Back in 4.7 s | 0.1 s |
| 2 | A dispatcher dies | The other one finishes what it left halfway. Back in 4.7 s | 0.1 s |
| 3 | The bank dies with payments in memory | It had already said yes. It never confirms them, so they are sent again | 0.1 s |
| 4 | The primary database dies | Another instance takes over in 18.5 s, with everything that had been accepted. Fifteen of them are on purpose: it waits for the old one's lease to expire, so there are never two | 21.6 s |
| 5 | Someone deletes a network rule by hand | The alert fires after 91 s. `terraform plan` points at the missing rule, `apply` puts it back and the backlog is gone in 11.2 s. The other bank never notices | 0.1 s |
| 6 | A version that can't start is deployed | It never serves anyone, and Helm rolls back on its own | 0.1 s |
| 7 | The primary database's node is drained | It hands over before leaving. Whole again on another node after 11.5 s | 5.7 s |

**24,000 payments accepted and 24,000 credited, equal to the cent** across three separately kept ledgers: the
client's, Courier's and each bank's. A sender that settled for "received" would have lost 310, worth $13,318,836.01 MXN
and $1,765,960.21 USD. 2,278 arrived more than once and were credited once.

The run repeats whenever the service or the platform changes, and once a week, in a cluster that is created and destroyed
inside GitHub Actions. What this one left behind: [docs/evidencia](docs/evidencia/README.md).

## How it works

1. **Accept.** The payment and its pending entry are written in a single transaction, on two PostgreSQL nodes, before
   answering 202. The client's key means a repeated request doesn't create a second payment.
2. **Send.** Each bank has its own dispatcher. It leases a batch for 20 seconds; if it dies, the lease expires and
   another one picks the batch up. Nothing stays locked in the database while it sends.
3. **Confirm.** The bank stores the payment and reports back with a signed acknowledgment that carries a fingerprint of
   what it stored. If that doesn't arrive within 10 seconds, the same message goes out again with the same key, and the
   bank recognizes it.
4. **Watch.** Alerts look at the age of what is pending, at what the bank says it stored and at the error budget. Each
   one is tested by making it fire.

[Diagrams and layers](docs/arquitectura/README.md#6-el-servicio) · [Eleven decisions and what each one
cost](docs/adr/) · [What to do when it fires](RUNBOOK.md#el-servicio-en-kubernetes)

## Try it

| | |
|---|---|
| In your browser | [ch-demo-acuse.vercel.app](https://ch-demo-acuse.vercel.app): the idea in three minutes, with simulated receivers |
| That demo on your machine | `docker build -t acuse . && docker run --rm -p 8000:8000 acuse` |
| The whole service | Two `terraform apply` and one command to break it: [plataforma/README.md](plataforma/README.md) |

## What it isn't

- **The banks are simulated.** They answer yes first and store later, which is exactly the behavior to survive, but they
  don't speak any real bank's format.
- **It hasn't run in a cloud.** The lab is a four-node cluster on a single machine. What production would still need is in
  [ADR 0010](docs/adr/0010-dos-pilas-y-lo-que-no-cubren.md).
- **It doesn't identify the client.** The bank's acknowledgment is signed; whoever requests the payment isn't
  authenticated yet.
- **Delivery is at least once.** Not crediting twice depends on the bank honoring the key. A bank that ignores it can
  credit twice, and Courier has no way to stop that.

## How it's tested

[133 rules, each with its own test](docs/reglas.md); one more test checks that none is missing.

| | |
|---|---|
| Crashes halfway through | 144 histories that kill the dispatcher and the bank at every step: no payment lost or duplicated. The same walk with a sender that settles for the 202 loses 17 |
| Races and locks | Against PostgreSQL, in CI |
| Contract | Schemathesis generates requests from the [service's OpenAPI](docs/api/servicio.json) and the demo's |
| Alerts | `promtool` makes each one fire with series built for it |
| Infrastructure | `terraform test`, `tflint`, `kubeconform` and Trivy, without starting anything |
| The ledgers | The reconciliation alters one row in every possible way and checks that it notices |

```bash
pip install -r requirements-dev.txt && pytest -q
```

Every change also goes through CodeQL, Semgrep, Trivy, gitleaks over the full history and a software bill of materials
([SECURITY.md](SECURITY.md)).

## License

MIT. See [LICENSE](LICENSE).
