package com.zhixue.common.web;

import org.junit.jupiter.api.Test;
import org.slf4j.MDC;
import org.springframework.mock.web.MockHttpServletRequest;
import org.springframework.mock.web.MockHttpServletResponse;

import java.io.IOException;
import java.util.HashSet;
import java.util.List;

import static org.junit.jupiter.api.Assertions.*;

class TracePropertyTest {
    @Test
    void successAndErrorPathsShareOneTraceAndNeverLeakItToTheNextRequest() throws Exception {
        var filter = new TraceIdFilter();
        var seen = new HashSet<String>();
        for (int i = 0; i < 25; i++) {
            for (boolean fail : List.of(true, false)) {
                var req = new MockHttpServletRequest();
                var res = new MockHttpServletResponse();
                req.addHeader("X-Trace-Id", "untrusted");
                try {
                    filter.doFilter(req, res, (request, response) -> {
                        String id = res.getHeader("X-Trace-Id");
                        assertNotNull(id);
                        assertTrue(id.matches("t-[0-9]{8}-[0-9a-f]{16}"), id);
                        assertTrue(seen.add(id), id);
                        assertEquals(id, request.getAttribute("traceId"));
                        assertEquals(id, MDC.get("traceId"));
                        if (fail) throw new IOException("模拟中断");
                    });
                    assertFalse(fail);
                } catch (IOException expected) {
                    assertTrue(fail);
                    assertEquals("模拟中断", expected.getMessage());
                }
                assertNull(MDC.get("traceId"));
            }
        }
        assertEquals(50, seen.size());
    }
}
