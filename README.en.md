# Courier · `acuse`

[![ci](https://github.com/christianescamilla15-cell/acuse/actions/workflows/ci.yml/badge.svg)](https://github.com/christianescamilla15-cell/acuse/actions/workflows/ci.yml)
[![plataforma](https://github.com/christianescamilla15-cell/acuse/actions/workflows/plataforma.yml/badge.svg)](https://github.com/christianescamilla15-cell/acuse/actions/workflows/plataforma.yml)
[![seguridad](https://github.com/christianescamilla15-cell/acuse/actions/workflows/seguridad.yml/badge.svg)](https://github.com/christianescamilla15-cell/acuse/actions/workflows/seguridad.yml)

[Español](README.md) · **English**

**A bank saying yes doesn't mean it has the payment.**

Courier sends payment orders to banks and doesn't call one delivered until the bank confirms, with a signature, what it
actually stored. This repository holds the service, the platform it runs on (Kubernetes, Terraform, Helm, PostgreSQL and
Prometheus) and a lab that breaks all of it in eight ways while payments keep coming in.

The code and the detailed docs are in Spanish; this page covers what you need to judge the project.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/evidencia/corrida-en-oscuro.svg">
  <img src="docs/evidencia/corrida-en-claro.svg" alt="Someone deletes a network rule: successful sends go up and not one payment is confirmed. With the rule gone, sends answered by banco-norte go up, because whatever nobody confirms goes out again. The age of the oldest unconfirmed payment reaches 105 seconds. banco-sur doesn't fall behind.">
</picture>

Failure 5 is the one most systems miss. Someone deletes, by hand, the network rule the bank uses to report back what it
stored. The bank keeps answering "received", so the sender never sees a single error. The alert fires after **94 s**
because it watches something else: how long the oldest unconfirmed payment has been waiting.

## Eight failures in one run

| | Failure | What happened | Without accepting payments |
|---:|---|---|---:|
| 1 | An API replica dies | The other two keep accepting. Back in 4.6 s | 0.1 s |
| 2 | A dispatcher dies with sends in flight | When its turn expires, another one finishes them: 6 payments, confirmed in 20.3 s | 0.5 s |
| 3 | The bank dies with payments in memory | It had already said yes. It never confirms them, so they are sent again | 0.0 s |
| 4 | The primary database dies | Another instance takes over in 18.4 s, with everything that had been accepted. Of those, 15 are on purpose: it waits for the old one's turn to expire, so there are never two | 21.1 s |
| 5 | Someone deletes a network rule by hand | The alert fires after 94 s. `terraform plan` points at the missing rule, `apply` puts it back and the backlog is gone in 10.2 s. The other bank never notices | 0.5 s |
| 6 | A version that can't start is deployed | It never serves anyone, and Helm rolls back on its own to the previous one, which can work with the database the new one left | 0.7 s |
| 7 | The primary database's node is drained | It hands over before leaving. Once the node is back, it has three instances again in 11.2 s | 6.4 s |
| 8 | Kubernetes stops answering for 40 s | Payments don't go through it: nothing stops, not even the database | 0.4 s |

A few tenths of a second is the normal gap between two payments: nothing paused there.

**36,000 payments accepted and 36,000 credited, equal to the cent** across three separately kept ledgers: the
client's, Courier's and each bank's. A sender that settled for "received" would have lost 28, worth
$1,067,614.74 MXN and $137,477.79 USD. 2,140 arrived more than once and were credited once.

The run repeats whenever the service or the platform changes, and once a week, in a cluster that is created and destroyed
inside GitHub Actions. What this one left behind: [docs/evidencia](docs/evidencia/README.md).

## Three defects, before and after

The lab found the last one. The other two came out of a code review, and the lab learned to cause them before anything was
fixed:

| | [Before](https://github.com/christianescamilla15-cell/acuse/actions/runs/51336962590) | [After](https://github.com/christianescamilla15-cell/acuse/actions/runs/51354520078) |
|---|---:|---:|
| If Kubernetes stopped answering, a healthy database shut itself down: our own network rules kept its copies from talking to each other ([ADR 0007](docs/adr/0007-postgresql-y-bandeja-de-salida.md)) | 31 s without accepting payments | 0.4 s |
| After rolling back, a new pod of the previous version couldn't start on the database the other one left | Never started | Starts in 3.4 s |
| With the database down, requests were left hanging ([ADR 0011](docs/adr/0011-contestar-que-no-de-inmediato.md)) | [799 without an answer](https://github.com/christianescamilla15-cell/acuse/actions/runs/51308229430) | 0 |

## How it works

1. **Accept.** Each client signs its requests with its own secret key. The payment and its pending entry are written in a
   single transaction, on two PostgreSQL nodes, before answering 202. Each payment carries an idempotency key, so repeating
   the request doesn't create a second one.
2. **Send.** Each bank has two dispatchers of its own. They lease a batch for 20 seconds; if one dies, the lease expires
   and another one picks the batch up. Nothing stays locked in the database while they send.
3. **Confirm.** The bank stores the payment and reports back with an acknowledgment signed with its own key, carrying a
   fingerprint of what it stored. If that doesn't arrive within 10 seconds, the same message goes out again with the same
   key, and the bank recognizes it.
4. **Watch.** Alerts look at the age of what is pending, at what the bank says it stored and at the error budget. Each
   one is tested by making it fire.

[Diagrams and layers](docs/arquitectura/README.md#6-el-servicio) · [Fourteen decisions and what each one
cost](docs/adr/) · [What to do when it fires](RUNBOOK.md#el-servicio-en-kubernetes)

## Try it

<a href="https://ch-demo-acuse.vercel.app/?lang=en"><img src="docs/capturas/demo-en.png" alt="The demo. The bank was set to crash before saving. The other system says “Delivered” and the bank credited $0.00: lost. Courier got no confirmation, sent it again, and the bank credited $1,520.75: arrived."></a>

The demo plays 144 recorded stories of the service: each one crashes the sender, the bank or both, two rounds in a row. A
system that settles for “received” loses 17 of those payments. Courier loses none.

| | |
|---|---|
| In your browser | [ch-demo-acuse.vercel.app](https://ch-demo-acuse.vercel.app/?lang=en): choose what crashes, and when, and see who loses the payment |
| The model, on your machine | `docker build -t acuse . && docker run --rm -p 8000:8000 acuse`: a dashboard that walks through the idea in three minutes ([script, in Spanish](docs/modelo.md#el-tablero)) |
| The whole service | Two `terraform apply` and one command to break it: [plataforma/README.md](plataforma/README.md) |
| What it would need from AWS | Terraform, with a rehearsal that creates and destroys it with no account and no cost: [plataforma/aws](plataforma/aws/README.md) (in Spanish) |

## What it isn't

- **The banks are simulated.** They answer yes first and store later, which is exactly the behavior to survive, but they
  don't speak any real bank's format. Connecting one takes a contract with it, its credentials and its test environment.
- **It hasn't run in a cloud.** The lab is a four-node cluster on a single machine. The AWS infrastructure is written in
  Terraform and applied against an emulator, minus eleven pieces it doesn't support. What it would cost and what
  production still needs is in
  [ADR 0013](docs/adr/0013-la-nube-en-terraform.md) (in Spanish).
- **It knows which system is asking, not which person.** Whoever reopens or closes a payment that was set aside types
  their name, and nobody checks it. It doesn't limit how much each client can request, and it doesn't encrypt incoming
  traffic: that belongs in front of it ([ADR 0014](docs/adr/0014-quien-pide-un-pago.md), in Spanish).
- **Delivery is at least once.** Not crediting twice depends on the bank honoring the key. A bank that ignores it can
  credit twice, and Courier has no way to stop that.

## How it's tested

[160 rules, each with its own test](docs/reglas.md); one more test checks that none is missing.

| | |
|---|---|
| Crashes halfway through | 144 histories that kill the dispatcher and the bank at every step: no payment lost or duplicated. The same walk with a sender that settles for the 202 loses 17 |
| Races and locks | Against PostgreSQL, in CI |
| Contract | Schemathesis generates requests from the [service's OpenAPI](docs/api/servicio.json) and the model's |
| Alerts | `promtool` makes each one fire with series built for it |
| Infrastructure | `terraform test`, `tflint`, `kubeconform` and Trivy, without starting anything |
| The ledgers | A copy of the ledgers is tampered with in thirteen ways, and the reconciliation notices all of them |

```bash
pip install -r requirements-dev.txt && pytest -q
```

Every change also goes through CodeQL, Semgrep, Trivy, gitleaks over the full history and a software bill of materials
([SECURITY.md](SECURITY.md)).

## License

MIT. See [LICENSE](LICENSE).
