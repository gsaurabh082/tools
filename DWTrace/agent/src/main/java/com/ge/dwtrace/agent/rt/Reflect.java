package com.ge.dwtrace.agent.rt;

import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;

/**
 * Reflective access to DoseWatch objects, so the agent has no compile-time dependency on DoseWatch classes. Every lookup is cached
 * and every failure returns null: a DoseWatch version that renames a method degrades the trace, never DoseWatch.
 */
final class Reflect {

	private static final Object MISSING = new Object();
	private static final Map<String, Object> CACHE = new ConcurrentHashMap<>();

	private Reflect() {
	}

	static Object call(Object target, String name, Object... args) {
		if (target == null) {
			return null;
		}
		try {
			Method method = method(target.getClass(), name, args.length);
			return method == null ? null : method.invoke(target, args);
		} catch (ReflectiveOperationException | RuntimeException e) {
			return null;
		}
	}

	static Object field(Object target, String name) {
		if (target == null) {
			return null;
		}
		try {
			Field field = field(target.getClass(), name);
			return field == null ? null : field.get(target);
		} catch (ReflectiveOperationException | RuntimeException e) {
			return null;
		}
	}

	private static Method method(Class<?> type, String name, int arity) {
		String key = type.getName() + '#' + name + '/' + arity;
		Object cached = CACHE.get(key);
		if (cached != null) {
			return cached == MISSING ? null : (Method) cached;
		}
		for (Class<?> c = type; c != null; c = c.getSuperclass()) {
			for (Method m : c.getDeclaredMethods()) {
				if (m.getName().equals(name) && m.getParameterCount() == arity) {
					try {
						m.setAccessible(true);
					} catch (RuntimeException e) {
						continue;
					}
					CACHE.put(key, m);
					return m;
				}
			}
		}
		CACHE.put(key, MISSING);
		return null;
	}

	private static Field field(Class<?> type, String name) {
		String key = type.getName() + '.' + name;
		Object cached = CACHE.get(key);
		if (cached != null) {
			return cached == MISSING ? null : (Field) cached;
		}
		for (Class<?> c = type; c != null; c = c.getSuperclass()) {
			try {
				Field f = c.getDeclaredField(name);
				f.setAccessible(true);
				CACHE.put(key, f);
				return f;
			} catch (NoSuchFieldException | RuntimeException e) {
				// try the superclass
			}
		}
		CACHE.put(key, MISSING);
		return null;
	}
}
