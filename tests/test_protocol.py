"""End-to-end tool exchange over the MCP SDK. Mock ports never start a slicer or a native process."""

import asyncio
import json

from mcp.shared.memory import create_connected_server_and_client_session
from test_merge import BOTH, A, B, harness as harness
from conftest import ROOT


def test_both_in_one_session_with_inert_ports(harness):
    import studio

    ports, files = harness

    async def scenario():
        timeline = {}
        router = studio.Router(BOTH)
        async with create_connected_server_and_client_session(
            router.service()
        ) as client:

            async def request(tool, **args):
                result = await client.call_tool(tool, args)
                assert not result.isError, (tool, result.content[0].text[:250])
                return result.structuredContent

            assert len((await client.list_tools()).tools) == 24
            prepared = {}
            for brand in BOTH:
                base = dict(brand=brand, request_id="demo-order-" + brand)
                attempt = await client.call_tool(
                    "prepare_print",
                    dict(**base, gcode_path=files[brand], background=False),
                )
                assert attempt.isError
                ready = await request("prepare_print", **base, gcode_path=files[brand])
                assert (
                    ready["brand"] == brand
                    and ready["background"]
                    and ready["state"] == "ready"
                )
                prepared[brand] = dict(
                    **base,
                    printer_name=ready["printer_name"],
                    review_id=ready["review_id"],
                )
                timeline[brand] = dict(
                    preview=ready["state"], background=ready["background"]
                )
            for brand in BOTH:
                values = dict(
                    **prepared[brand],
                    confirm_send=True,
                    bed_clear=True,
                    material_checked=True,
                )
                wrong = await client.call_tool(
                    "send_print", {**values, "brand": B if brand == A else A}
                )
                assert wrong.isError
                sent = await request("send_print", **values)
                assert sent["state"] == "official_success" and sent["submitted"]
                timeline[brand]["sent"] = sent["state"]
                stopped = await request(
                    "cancel_print",
                    brand=brand,
                    request_id=values["request_id"],
                    printer_name=values["printer_name"],
                    confirm_cancel=True,
                )
                assert (
                    stopped["state"] == "cancelled"
                    and stopped["cancellation"]["verified"] is True
                )
                timeline[brand].update(
                    stopped=stopped["state"],
                    verified=stopped["cancellation"]["verified"],
                )
                assert (await request("send_print", **values))["state"] == "cancelled"
            requests = (await request("list_print_requests"))["items"]
            assert len(requests) == 2 and {r["brand"] for r in requests} == set(BOTH)
            assert (
                ports[A].submits
                == ports[A].stop_clicks
                == ports[B].calls.count("send")
                == ports[B].calls.count("workbench_stop")
                == 1
            )
            return {
                "mode": "simulation",
                "physical_action": False,
                "adapters": timeline,
            }

    result = asyncio.run(asyncio.wait_for(scenario(), 40))
    (ROOT / "build/simulation.json").write_text(json.dumps(result, indent=2), "utf8")
