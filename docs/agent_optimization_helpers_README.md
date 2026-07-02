# Agent Optimization Helpers

These TCL commands read **only** from `database/<design>/` and convert the extracted reports into OpenROAD constraints. The intent is not just to parse CSVs, but to apply purposeful, design-aware limits based on what each metric actually means.

### How to use in your script
```tcl
source agent_optimization_helpers.tcl
```

### Global Options
- `-design <name>`: Required for every thresholded command. Name of the design folder under `database/`.
- `-db_root <path>`: Optional. Overrides the default database root (`/root/database`).
- `-above <float>`: Required for thresholded use unless `-below` is provided. Applies to values **greater than or equal** to this threshold.
- `-below <float>`: Required for thresholded use unless `-above` is provided. Applies to values **less than or equal** to this threshold.
- `set_agent_db_root <path>`: Optional helper if you want to set the root once.

*You must provide `-design` and at least one of `-above` or `-below` for every thresholded command.*

---

### Commands, Purpose, and Effects

#### 1. `set_dense_dont_touch`
**Source:** `cell_density.csv` (`cell_name, placement_density`)

**Required flags:** `-design` and at least one of `-above` or `-below`

**Purpose:** Lock instances in congested regions so resizer cannot upsize or restructure them.

**Effect:** Reduces placement/routing churn in hot spots, but can block timing fixes if applied too broadly.

**Example:**
```tcl
set_dense_dont_touch -design ariane -above 95.0
```

---

#### 2. `set_internal_power_dont_touch`
**Source:** `instance_internal_power.csv` (`Name, Internal_uW`)

**Required flags:** `-design` and at least one of `-above` or `-below`

**Purpose:** Internal power is dominated by gate-level switching inside cells and grows with cell size and input slew. Use this to prevent the resizer from upsizing cells that already burn a lot of internal power.

**Effect:** Preserves power in locally hot logic, but can cap timing improvements on internal-heavy paths.

**Example:**
```tcl
set_internal_power_dont_touch -design aes_cipher_top -above 0.05
```

---

#### 3. `set_leakage_power_dont_touch`
**Source:** `instance_leakage_power.csv` (`Name, Leakage_uW`)

**Required flags:** `-design` and at least one of `-above` or `-below`

**Purpose:** Leakage is static and strongly tied to Vt choice and cell size. This is useful when leakage dominates your power budget and you want to prevent replacements that silently shift to low-Vt or oversized variants.

**Effect:** Avoids leakage blow-ups but can reduce slack recovery options in setup repair.

**Example:**
```tcl
set_leakage_power_dont_touch -design nvdla_a -above 0.001
```

---

#### 4. `set_switching_power_dont_touch`
**Source:** `instance_switching_power.csv` (`Name, Switching_nW`)

**Required flags:** `-design` and at least one of `-above` or `-below`

**Purpose:** Switching power depends on activity. Locking the highest switching instances keeps resizer from making highly active cells even more power-hungry.

**Effect:** Protects dynamic power and thermal hotspots, but can trap timing if the active net is critical.

**Example:**
```tcl
set_switching_power_dont_touch -design jpeg_encoder -above 50.0
```

---

#### 5. `set_fanout_dont_touch`
**Source:** `fanout.csv` (`inst_name, master_name, total_fanout`)

**Required flags:** `-design` and at least one of `-above` or `-below`

**Purpose:** High-fanout drivers are often already structurally optimal; locking them prevents aggressive buffering or upsizing that can destabilize routing or cause power spikes.

**Effect:** Reduces fanout churn, but can block buffering-based slack fixes.

**Example:**
```tcl
set_fanout_dont_touch -design nvdla_c -above 50
```

---

#### 6. `set_custom_dont_use`
**Source:** None (explicit list)

**Required flags:** `-cells`

**Purpose:** Use only when you intentionally want to ban specific library cell types.

**Effect:** Reduces the resizer search space, so misuse can degrade QoR. Use it for known-problematic cell types.

**Example:**
```tcl
set_custom_dont_use -cells "DLY1X1_ASAP7_75t_R DLY2X1_ASAP7_75t_R"
```
