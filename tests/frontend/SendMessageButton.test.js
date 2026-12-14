import { mount } from "@vue/test-utils";
import { afterEach, describe, expect, it, vi } from "vitest";
import SendMessageButton from "../../meshchatnext/src/frontend/components/messages/composer/SendMessageButton.vue";
import clickOutside from "../../meshchatnext/src/frontend/libs/clickOutside.js";

describe("compact delivery options", () => {
    let wrapper;
    function setup() {
        vi.useFakeTimers();
        wrapper = mount(SendMessageButton, {
            attachTo: document.body,
            props: { compact: true, canSendMessage: true, canOpenSendMenu: true, deliveryMethod: null },
            global: { plugins: [clickOutside], mocks: { $t: (key) => key } },
        });
        return wrapper.get("button");
    }
    afterEach(() => {
        wrapper?.unmount();
        vi.useRealTimers();
    });

    it.each([450, 550])("keeps delivery options open when Android sends contextmenu at %i ms", async (delay) => {
        const send = setup();
        await send.trigger("pointerdown");
        await vi.advanceTimersByTimeAsync(delay);
        await send.trigger("contextmenu");
        await send.trigger("pointerup");
        await send.trigger("click");
        expect(wrapper.emitted("send")).toBeUndefined();
        const direct = wrapper.findAll("button").find((b) => b.text() === "messages.send_over_direct_link");
        expect(direct).toBeDefined();
        await direct.trigger("click");
        expect(wrapper.emitted("delivery-method-changed")).toEqual([["direct"]]);
        expect(wrapper.emitted("send")).toBeUndefined();
    });

    it("sends once for an ordinary tap and ignores a cancelled press", async () => {
        const send = setup();
        await send.trigger("pointerdown");
        await send.trigger("pointercancel");
        await send.trigger("click");
        expect(wrapper.emitted("send")).toBeUndefined();
        await send.trigger("pointerdown");
        await send.trigger("pointerup");
        await send.trigger("click");
        await vi.advanceTimersByTimeAsync(600);
        expect(wrapper.emitted("send")).toHaveLength(1);
        expect(wrapper.findAll("button")).toHaveLength(1);
    });
});
